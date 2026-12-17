import sx_log
import os
import sys
import time
import json
import re
import socket
import threading
import updater_security
import package_fs
import privacy_consent
import urllib.error
import urllib.parse
import urllib.request
import webbrowser

# WebView2 / Chromium flags: hardware rasterization and accelerated canvas. The dedicated GPU
# is no longer forced (it competed with MSFS); see webview_flags.py for the opt-in setting.
import webview_flags
webview_flags.apply()

import webview
from datetime import datetime
import flight_rig_optimizer
import flight_perf_tracker
import flight_bug_reporter
import hangar_scanner
import dispatch_engine
import msfs_lifecycle
import gatefinder_bridge
from scanner import run_scan, get_settings, save_settings, load_ratings, save_rating, save_custom_price, save_custom_category, load_custom_prices, get_estimated_price, get_default_gsx_path, load_airport_database, SPECIAL_BUNDLE_MAP, OUTPUT_JSON_PATH, compute_scan_delta, build_library_snapshot, SNAPSHOT_JSON_PATH, get_resource_file_path, audit_all_gsx_profiles, audit_single_airport_gsx, extract_icao_from_gsx_filename, find_bundled_gsx, bundle_gsx_files, _normalize_gsx_stem, USER_DATA_DIR, IS_LITE, APP_VERSION, apply_user_scenery_audit_override, reconcile_cached_addons_metadata, get_active_sim, get_simulator_environment_summary, switch_active_sim_workspace, auto_detect_default_paths, is_content_xml_2020, is_content_xml_package_active, invalidate_content_xml_cache, _detect_running_sim_version_fast

def _xml_active_value(enabled_bool, is_2020=False):
    if is_2020:
        return 'true' if enabled_bool else 'false'
    return 'Activated' if enabled_bool else 'UserDisabled'

def _xml_is_disabled(elem, is_2020=False):
    return not is_content_xml_package_active(elem, is_2020=is_2020)

def _xml_is_system_disabled(elem):
    return str(elem.get('active') or '').strip().lower() == 'systemdisabled'

def _expand_store_sub_dirs(dp):
    """Expands MSFS 2020 Official root into OneStore / Steam subdirectories when present."""
    if not dp or not os.path.exists(dp):
        return []
    subs = []
    for sub_name in ('OneStore', 'Steam'):
        cand = os.path.join(dp, sub_name)
        if os.path.isdir(cand):
            subs.append(cand)
    return subs if subs else [dp]

try:
    import webview.platforms.winforms as wf
    if hasattr(wf, 'OpenFolderDialog'):
        wf.OpenFolderDialog.foldersFilter = 'All Files (*.*)|*.*'
except Exception:
    pass

ISOLATION_SNAPSHOT_FILE = os.path.join(USER_DATA_DIR, "flight_isolation_snapshot.json")
# Journal of every scenery folder/file SceneryX moved aside instead of overwriting (see package_fs.py)
package_fs.JOURNAL_PATH = os.path.join(USER_DATA_DIR, "moved_aside.jsonl")

def save_isolation_snapshot(snapshot_data):
    """Atomically persists the flight mode isolation state for guaranteed 1-click lossless rollback."""
    try:
        os.makedirs(USER_DATA_DIR, exist_ok=True)
        package_fs.write_text_atomic(ISOLATION_SNAPSHOT_FILE, json.dumps(snapshot_data, indent=2, ensure_ascii=False))
    except Exception as e:
        print(f"Error saving isolation snapshot: {e}")

def load_isolation_snapshot():
    """Loads the active flight isolation snapshot if present."""
    try:
        if os.path.exists(ISOLATION_SNAPSHOT_FILE):
            with open(ISOLATION_SNAPSHOT_FILE, 'r', encoding='utf-8') as f:
                return json.load(f)
    except Exception as e:
        print(f"Error loading isolation snapshot: {e}")
    return None

def clear_isolation_snapshot():
    """Clears the active flight isolation snapshot after successful restore."""
    try:
        if os.path.exists(ISOLATION_SNAPSHOT_FILE):
            os.remove(ISOLATION_SNAPSHOT_FILE)
    except Exception as e:
        print(f"Error removing isolation snapshot: {e}")

# Known secondary / duplicate packages that must stay disabled to prevent conflict resurrection
KNOWN_CONFLICT_SECONDARY_PACKAGES = {
    'EDDF': ['virtualfra-eddf'],
    'LSZH': ['fs24-microsoft-airport-lszh-zurich', 'fs24-asobo-airport-lszh'],
    'EGKK': ['gatwick'],
    'CYVR': ['joelster-airport-cyvr-vancouver'],
    'LECO': ['fs24-microsoft-airport-leco-a-coruna'],
    'LPMA': ['fs24-asobo-airport-lpma-madeira'],
    'LFKB': ['fs20-orbx-airport-lfkb-bastia'],
    'LHBP': ['fs24-microsoft-scenery-budapest-rbr2']
}

def _get_enforced_conflict_secondary_packages_lower(settings=None, airports_cache=None):
    """
    Returns the lowercase set of secondary conflicting package names that should remain disabled.
    Safety guarantees:
    1. Respects explicit user choices stored in settings['resolved_conflicts'][icao].
    2. Only enforces disabling a secondary package for `icao` when at least one OTHER non-default
       primary scenery package is actually installed for that `icao` (never disables a user's sole scenery).
    """
    enforced = set()
    try:
        st = settings if isinstance(settings, dict) else get_settings()
        rc_map = st.get("resolved_conflicts", {}) if isinstance(st, dict) else {}
        if not isinstance(rc_map, dict):
            rc_map = {}

        if airports_cache is None and OUTPUT_JSON_PATH and os.path.exists(OUTPUT_JSON_PATH):
            try:
                with open(OUTPUT_JSON_PATH, "r", encoding="utf-8") as af:
                    loaded_ap = json.load(af)
                    if isinstance(loaded_ap, list):
                        airports_cache = loaded_ap
                    elif isinstance(loaded_ap, dict) and isinstance(loaded_ap.get("airports"), list):
                        airports_cache = loaded_ap["airports"]
            except Exception:
                airports_cache = None

        if not isinstance(airports_cache, list):
            return enforced

        icao_sources_map = {}
        for ap in airports_cache:
            if isinstance(ap, dict):
                ic = str(ap.get("icao") or "").strip().upper()
                if ic:
                    icao_sources_map[ic] = ap.get("all_sources") or []

        for icao, sec_list in KNOWN_CONFLICT_SECONDARY_PACKAGES.items():
            ic_up = icao.upper()
            sec_clean_list = [(k[:-9] if k.endswith('.disabled') else k).lower() for k in sec_list]
            sec_norm_set = {re.sub(r'^(community|official)?(fs20|fs24)?-?', '', k) for k in sec_clean_list}
            sec_all_set = set(sec_clean_list) | sec_norm_set

            sources = icao_sources_map.get(ic_up) or []
            has_other_primary = False
            for src in sources:
                if not isinstance(src, dict):
                    continue
                fn = str(src.get("folder_name") or "").strip()
                if not fn or fn.lower().startswith("msfs-default-") or src.get("is_default"):
                    continue
                fn_clean = (fn[:-9] if fn.endswith(".disabled") else fn).lower()
                fn_norm = re.sub(r'^(community|official)?(fs20|fs24)?-?', '', fn_clean)
                if fn_clean not in sec_all_set and fn_norm not in sec_all_set:
                    has_other_primary = True
                    break

            if not has_other_primary:
                continue

            rc_entry = rc_map.get(ic_up)
            chosen_clean = ""
            chosen_norm = ""
            if isinstance(rc_entry, dict):
                chosen_raw = str(rc_entry.get("chosen") or "").strip()
                chosen_clean = (chosen_raw[:-9] if chosen_raw.endswith(".disabled") else chosen_raw).lower()
                chosen_norm = str(rc_entry.get("chosen_norm") or re.sub(r'^(community|official)?(fs20|fs24)?-?', '', chosen_clean)).strip().lower()

            for k_clean in sec_clean_list:
                k_norm = re.sub(r'^(community|official)?(fs20|fs24)?-?', '', k_clean)
                if chosen_clean and (
                    chosen_clean == k_clean
                    or chosen_norm == k_norm
                    or (chosen_clean == "default")
                ):
                    continue
                enforced.add(k_clean)
    except Exception as e:
        print(f"[ConflictSafeguard] Notice evaluating enforced secondary conflicts: {e}")
    return enforced


def auto_resolve_known_conflicts():
    """
    Guarantees that secondary conflicting packages remain disabled so conflicts never resurrect.
    Only keeps secondary packages disabled when a primary scenery is present and not overridden by user choice.
    """
    try:
        comm_dirs = []
        settings = get_settings()
        enforced_sec_lower = _get_enforced_conflict_secondary_packages_lower(settings=settings)
        if not enforced_sec_lower:
            return
        enforced_norm_lower = {re.sub(r'^(community|official)?(fs20|fs24)?-?', '', k) for k in enforced_sec_lower}

        for cfg in settings.get("scan_paths", []):
            if not cfg.get('enabled', True):
                continue
            dp = cfg.get('path', '')
            if dp and os.path.exists(dp):
                comm_dirs.append(dp)
                for store_sub in ('OneStore', 'Steam'):
                    sub_dir = os.path.join(dp, store_sub)
                    if os.path.isdir(sub_dir):
                        comm_dirs.append(sub_dir)

        # 1. Physical folders on disk (Community)
        for cd in comm_dirs:
            for icao, sec_list in KNOWN_CONFLICT_SECONDARY_PACKAGES.items():
                for sec_name in sec_list:
                    clean_sec = sec_name[:-9] if sec_name.endswith('.disabled') else sec_name
                    if clean_sec.lower() not in enforced_sec_lower:
                        continue
                    sec_path = os.path.join(cd, clean_sec)
                    dis_path = sec_path + '.disabled'
                    if os.path.exists(sec_path) or os.path.islink(sec_path) or (hasattr(os.path, 'isjunction') and os.path.isjunction(sec_path)):
                        try:
                            disable_physical_package(sec_path)
                            print(f"[CONFLICT SAFEGUARD] Kept secondary package disabled on disk: {clean_sec}")
                        except Exception as e:
                            print(f"Error disabling secondary package {clean_sec}: {e}")
                    elif os.path.exists(dis_path) or os.path.islink(dis_path) or (hasattr(os.path, 'isjunction') and os.path.isjunction(dis_path)):
                        try:
                            disable_physical_package(dis_path)
                        except Exception as e:
                            print(f"Error ensuring manifest/layout disabled on {dis_path}: {e}")

        # 2. MSFS Content.xml (dialect-aware, strictly scoped to active simulator)
        for xml_path in get_content_xml_paths():
            if not os.path.exists(xml_path):
                continue
            try:
                import xml.etree.ElementTree as ET
                is_2020_xml = is_content_xml_2020(xml_path)
                tree = ET.parse(xml_path)
                root = tree.getroot()
                changed = False
                for p in root.findall('Package'):
                    name = p.get('name', '')
                    clean_name = (name[:-9] if name.endswith('.disabled') else name).lower()
                    clean_norm = re.sub(r'^(community|official)?(fs20|fs24)?-?', '', clean_name)
                    if clean_name in enforced_sec_lower or clean_norm in enforced_norm_lower:
                        if not _xml_is_disabled(p, is_2020=is_2020_xml):
                            p.set('active', _xml_active_value(False, is_2020=is_2020_xml))
                            changed = True
                            print(f"[CONFLICT SAFEGUARD] Set secondary package disabled in Content.xml: {name}")
                if changed:
                    tree.write(xml_path, encoding='utf-8', xml_declaration=True)
            except Exception as e:
                print(f"Error updating Content.xml in auto_resolve_known_conflicts: {e}")
    except Exception as ex:
        print(f"Error in auto_resolve_known_conflicts: {ex}")

PROTECTED_SYSTEM_KEYWORDS = [
    'modellib', 'commonlibrary', 'projectairports', 'genericairports',
    'travelbook', 'worlddiscovery', 'bush-trip', 'bushtrip', 'activities',
    'instruments', 'navdata', 'fs-base', 'freeflight',
    'tutorial', 'point-of-interest', 'simobjects',
    'passiveaircraft', 'animals', 'vehicles',
    'sceneryx', 'sceneryx-ingame-panel', 'wildbill75-sceneryx', 'autofps', 'beyondatc', 'toolbar', 'simbridge', 'sayintentions',
    'chaseplane', 'p42-util', 'aircraft', 'livery', 'liveries', 'fleet',
    'fsdreamteam-gsx', 'gsx-pro', 'gsx-efb', 'gsx-world-of-jetways', 'kt-gsx',
    'mobiflight', 'fsuipc', 'fslabs', 'fsrealistic',
    'wwtwasm', 'traffic', 'simbrief', 'fsipanel', 'gaist', 'navigraph',
    'fenix', 'pmdg', 'flybywire', 'a320', 'a319', 'a321', 'a350',
    'a220', 'b737', 'b747', 'b777', 'b787', 'justflight-aircraft', 'justflight-traffic', 'blackbox',
    'headwind', 'maddog', 'workingtitle',
    'avionics', 'effects', 'visualeffect',
    'inibuilds-aircraft', 'aerosoft-aircraft', 'milviz', 'blackbird',
    'hpg-', 'got-friends', 'simupdates', 'fs2crew',
    'active-sky', 'airbus', 'bombardier', 'beechcraft', 'concorde',
    'vessels', 'vessel', 'seafront', 'landmarks', 'landmark',
    'sightseeing', 'citytimes', 'city-times', 'city_times', 'citywow', 'city-wow', 'city_wow',
    'moderncities', 'modern-cities', 'modern_cities', 'citypack', 'city-pack', 'city_pack',
    'cityupdate', 'city-update', 'city_update', 'city-landmarks', 'city_landmarks', 'skyline', 'skylines',
    'asobo-scenery-', 'microsoft-scenery-', 'asobo-mission', 'mission-templates', 'fs-freeflight',
    'helipad-worldwide', 'monument-valley', '-rbr1', '-rbr2', '-rbr3', '-rbr4', '-rbr5', '-rbr6',
    'obstacles', 'obstacle', 'powerlines', 'powerline', 'windfarms', 'windfarm', 'windturbines', 'solarfarms',
    'cooling-towers', 'coolingtowers', 'we-love-vfr', 'welovevfr', 'mamudesign', 'puffinflight',
    'nightlighting', 'night-lighting', 'night_lighting', 'night-enhanced', 'nightenhanced', '3d-night',
    'terrain-mesh', 'elevation-mesh', 'coastline', 'coastlines', 'waterfix', 'water-fix', 'bijan', 'rex-accu', 'zinertek'
]

# Short or ambiguous tokens that must match on token boundaries and NEVER override an explicit '-airport-' package
PROTECTED_TOKEN_REGEX = re.compile(
    r'(?:^|[-_ ])(atr|fnx|fbw|crj|fsl|raas|asfs|hifi|salty|cowan|tfdi|wt21|pgg|arex|horizon|boeing|cessna|embraer|piper|helicopter|ships|ferry|ferries|mission|discovery|lidar)(?:$|[-_ \d])'
)

def is_core_or_library_package(pkg_path_or_name):
    """
    Bulletproof immunity detector:
    Guarantees that NO aircraft, livery, utility, tool, or core package
    can ever be classified as an airport scenery or disabled under any circumstances,
    while ensuring explicit airport packages (-airport-, SCENERY + scenery/) are never falsely exempted.
    """
    if not pkg_path_or_name:
        return False

    p_str = str(pkg_path_or_name).replace('\\', '/')
    p_lower = p_str.lower()

    # 1. Path-level checks for aircraft / livery dedicated directories
    if any(k in p_lower for k in [
        '/msfs_aircraft/', '/msfs_livery/', '/msfs_liveries/',
        'simobjects/airplanes', 'simobjects/rotorcraft', 'simobjects/boats'
    ]):
        return True

    # 2. Extract clean base folder name
    base_name = os.path.basename(p_str.rstrip('/'))
    if base_name.lower().endswith('.disabled'):
        base_name = base_name[:-9]
    base_lower = base_name.lower()

    # Remove standard MSFS Content.xml prefixes
    norm_name = re.sub(r'^(community|official)?(fs20|fs24)?-?', '', base_lower)

    # Check if package is an explicit airport package (and not a generic/model library)
    is_explicit_airport_pkg = (
        any(w in base_lower for w in ['-airport-', '_airport_', 'airport-', '-airfield-', '-aerodrome-', '-heliport-'])
        and not any(lib_w in base_lower for lib_w in ['modellib', 'model-lib', 'model_lib', 'commonlibrary', 'genericairports', 'generic-airports', 'projectairports', 'travelbook', 'landingchallenge', 'landing-challenge'])
        and not base_lower.endswith(('-models', '_models', '-library', '_library'))
    )

    # 3. String token checks against protected keywords
    if not is_explicit_airport_pkg:
        if any(k in base_lower or k in norm_name for k in PROTECTED_SYSTEM_KEYWORDS):
            return True
        if PROTECTED_TOKEN_REGEX.search(base_lower) or PROTECTED_TOKEN_REGEX.search(norm_name):
            return True
        if any(k in base_lower or k in norm_name for k in ['sound', 'bridges', 'harbor', 'harbour', 'marina', 'marinas', 'seaport', 'modellib', 'model-lib', 'model_lib', 'commonlibrary', 'object-library', 'object_library']):
            return True
        if base_lower.endswith(('-library', '_library', '-libraries', '_libraries')):
            return True
    else:
        # Even for explicit airport packages, always protect sceneryx/aircraft/livery if ever misnamed
        if any(k in base_lower for k in ['sceneryx', 'wildbill75', '-aircraft-', '-livery-']):
            return True

    # 4. Deep structural inspection if path is a directory
    target_dir = None
    if os.path.isdir(pkg_path_or_name):
        target_dir = pkg_path_or_name
    elif p_str.endswith('.disabled') and os.path.isdir(p_str[:-9]):
        target_dir = p_str[:-9]
    elif os.path.isdir(p_str + '.disabled'):
        target_dir = p_str + '.disabled'

    if target_dir:
        # content_type from manifest.json; stays '' when the manifest is missing or unreadable
        # (it used to be undefined then, which crashed the SimObjects check below with UnboundLocalError)
        ctype = ''
        # Check manifest.json content_type
        mpath = os.path.join(target_dir, 'manifest.json')
        if not os.path.exists(mpath):
            mpath = os.path.join(target_dir, 'manifest.json.disabled')
        if os.path.exists(mpath):
            try:
                with open(mpath, 'r', encoding='utf-8', errors='ignore') as mf:
                    mdata = json.load(mf)
                    ctype = str(mdata.get('content_type', '')).upper()
                    has_sc_dir = os.path.isdir(os.path.join(target_dir, 'scenery')) or os.path.isdir(os.path.join(target_dir, 'Scenery'))
                    if ctype and ctype != 'SCENERY':
                        if not (ctype == 'MISC' and has_sc_dir):
                            return True
            except Exception:
                pass

        # Check SimObjects presence (immune unless it is a genuine SCENERY package with a scenery/ folder containing static aircraft)
        so_dir = os.path.join(target_dir, 'SimObjects')
        if not os.path.exists(so_dir):
            so_dir = os.path.join(target_dir, 'SimObjects.disabled')
        if os.path.isdir(so_dir):
            has_sc_dir_so = os.path.isdir(os.path.join(target_dir, 'scenery')) or os.path.isdir(os.path.join(target_dir, 'Scenery'))
            is_scenery_with_static_simobjects = (
                (ctype == 'SCENERY' or is_explicit_airport_pkg)
                and has_sc_dir_so
                and not any(k in base_lower for k in ['-aircraft-', '-livery-', 'fsltl', 'aig-', 'justflight-traffic', 'gaist', 'seafront'])
            )
            if not is_scenery_with_static_simobjects:
                for sub in ['Airplanes', 'Rotorcraft', 'Boats', 'Airplanes.disabled', 'Rotorcraft.disabled', 'Boats.disabled']:
                    if os.path.isdir(os.path.join(so_dir, sub)):
                        return True

        # Check if package is streamed or contains .fsarchive containers
        is_streamed = 'streamed' in p_lower
        if not is_streamed and target_dir:
            try:
                is_streamed = any(f.endswith('.fsarchive') for f in os.listdir(target_dir) if os.path.isfile(os.path.join(target_dir, f)))
                if not is_streamed and os.path.isdir(os.path.join(target_dir, 'content')):
                    is_streamed = any(f.endswith('.fsarchive') for f in os.listdir(os.path.join(target_dir, 'content')))
            except Exception:
                pass

        if not is_streamed:
            # Check if package contains any scenery folder or compiled BGL files
            has_scenery_dir = os.path.isdir(os.path.join(target_dir, 'scenery')) or os.path.isdir(os.path.join(target_dir, 'Scenery'))
            if not has_scenery_dir:
                has_bgl = False
                lpath = os.path.join(target_dir, 'layout.json')
                if not os.path.exists(lpath):
                    lpath = os.path.join(target_dir, 'layout.json.disabled')
                if os.path.exists(lpath):
                    try:
                        with open(lpath, 'r', encoding='utf-8', errors='ignore') as lf:
                            ldata = json.load(lf)
                            has_bgl = any(c.get('path', '').lower().endswith(('.bgl', '.bgl.disabled')) for c in ldata.get('content', []))
                    except Exception:
                        pass
                if not has_bgl:
                    for root, dirs, files in os.walk(target_dir):
                        if any(f.lower().endswith(('.bgl', '.bgl.disabled')) for f in files):
                            has_bgl = True
                            break
                if not has_bgl:
                    # No scenery folder and no BGL files -> immune from scenery disabling!
                    return True

    return False

AIRPORTS_DB_CACHE = None

def resolve_package_icaos(pkg_name):
    if is_core_or_library_package(pkg_name):
        return set()

    global AIRPORTS_DB_CACHE
    if AIRPORTS_DB_CACHE is None:
        AIRPORTS_DB_CACHE, _, _ = load_airport_database()
    airports = AIRPORTS_DB_CACHE

    clean_fn = pkg_name.lower()
    if clean_fn.endswith('.disabled'):
        clean_fn = clean_fn[:-9]
    for prefix in ['communityfs20-', 'communityfs24-', 'officialfs20-', 'officialfs24-', 'fs20-', 'fs24-']:
        if clean_fn.startswith(prefix):
            clean_fn = clean_fn[len(prefix):]
            break

    if is_core_or_library_package(clean_fn):
        return set()

    found = set()
    if clean_fn in SPECIAL_BUNDLE_MAP:
        found.update(SPECIAL_BUNDLE_MAP[clean_fn])
    for b_key, b_icaos in SPECIAL_BUNDLE_MAP.items():
        if b_key in clean_fn:
            found.update(b_icaos)

    tokens = re.split(r'[-_ ]+', clean_fn)
    for t in tokens:
        t_l = t.lower()
        if any(k in t_l for k in [
            'fnx', 'fenix', 'pmdg', 'fbw', 'flybywire', 'a320', 'a319', 'a321', 'a350', 'a220',
            'b737', 'b747', 'b777', 'b787', 'crj', 'livery', 'liveries', 'fleet', 'simobjects',
            'fs20', 'fs24', 'vfra', 'pack', 'aero', 'vfr', 'mesh', 'tree', 'data'
        ]):
            continue
        t_upper = t.upper()
        if len(t_upper) == 4 and t_upper in airports:
            found.add(t_upper)
        else:
            m_pref = re.match(r'^([a-zA-Z]{4})(?:light|fix|lighting|night|scene|patch|jetway|taxiway|rwy|runway|\d)', t_l)
            if m_pref and m_pref.group(1).upper() in airports:
                found.add(m_pref.group(1).upper())

    return found

def get_folder_to_icaos_map(airports=None):
    if airports is None:
        if os.path.exists(OUTPUT_JSON_PATH):
            try:
                with open(OUTPUT_JSON_PATH, 'r', encoding='utf-8') as f:
                    airports = json.load(f)
            except Exception:
                airports = []
        else:
            airports = []

    folder_to_icaos = {}
    third_party_airport_pkgs = set()

    if airports:
        for ap in airports:
            icao = ap.get('icao')
            pricing = ap.get('pricing_type')
            for src in ap.get('all_sources', []):
                fn = src.get('folder_name', '')
                if fn:
                    fn_clean = fn[:-9] if fn.endswith('.disabled') else fn
                    fn_clean_lower = fn_clean.lower()
                    fn_norm = re.sub(r'^(community|official)?(fs20|fs24)?-?', '', fn_clean_lower)

                    folder_to_icaos.setdefault(fn_clean_lower, set()).add(icao)
                    folder_to_icaos.setdefault(fn_norm, set()).add(icao)
                    folder_to_icaos.setdefault(f"fs20-{fn_norm}", set()).add(icao)
                    folder_to_icaos.setdefault(f"fs24-{fn_norm}", set()).add(icao)
                    folder_to_icaos.setdefault(f"communityfs20-{fn_norm}", set()).add(icao)
                    folder_to_icaos.setdefault(f"communityfs24-{fn_norm}", set()).add(icao)

                    if pricing not in ['Asobo', 'Default'] and not src.get('is_asobo_official') and not src.get('is_default'):
                        third_party_airport_pkgs.add(fn_clean_lower)
                        third_party_airport_pkgs.add(fn_norm)
                        third_party_airport_pkgs.add(f"fs20-{fn_norm}")
                        third_party_airport_pkgs.add(f"fs24-{fn_norm}")
                        third_party_airport_pkgs.add(f"communityfs20-{fn_norm}")
                        third_party_airport_pkgs.add(f"communityfs24-{fn_norm}")

    return folder_to_icaos, third_party_airport_pkgs

_CACHED_CONTENT_XML_PATH = None
_CACHED_CONTENT_XML_SIM = None

def get_content_xml_paths(sim_version=None):
    """
    Returns Content.xml paths strictly scoped to the active simulator ('2020' or '2024')
    so dual-sim users never cross-contaminate MSFS 2020 and MSFS 2024 configurations.
    """
    local_appdata = os.getenv('LOCALAPPDATA', '')
    appdata = os.getenv('APPDATA', '')
    limitless_cache = os.path.join(local_appdata, r'Packages\Microsoft.Limitless_8wekyb3d8bbwe\LocalCache')
    msfs24_steam = os.path.join(appdata, r'Microsoft Flight Simulator 2024')
    msfs20_store_xml = os.path.join(local_appdata, r'Packages\Microsoft.FlightSimulator_8wekyb3d8bbwe\LocalCache\Content.xml')
    msfs20_steam_xml = os.path.join(appdata, r'Microsoft Flight Simulator\Content.xml')

    target_sim = str(sim_version or '').strip().lower()
    if target_sim not in ('2020', '2024', 'all'):
        try:
            target_sim = get_active_sim()
        except Exception:
            target_sim = '2024'

    paths = []

    def _add_path(p_str):
        if not p_str:
            return
        np = os.path.normpath(p_str)
        if not any(os.path.normcase(x) == os.path.normcase(np) for x in paths):
            paths.append(np)

    if target_sim in ('2024', 'all'):
        # 1. MSFS 2024 Store / Game Pass (Limitless) - Dynamically discover Xbox Gamertag profile folder and root LocalCache
        if os.path.exists(limitless_cache):
            main_limitless_xml = os.path.join(limitless_cache, 'Content.xml')
            sub_xmls = []
            try:
                for item in os.listdir(limitless_cache):
                    sub = os.path.join(limitless_cache, item)
                    if os.path.isdir(sub) and item not in ('Packages', 'PC', '$PC$', 'ModelLibCache', 'SceneryIndexes', 'SimObjects'):
                        sub_xml = os.path.join(sub, 'Content.xml')
                        if os.path.exists(sub_xml):
                            sub_xmls.append(sub_xml)
            except Exception:
                pass

            # Synchronization guarantee: If sub_xml exists but main_limitless_xml does not, copy it over!
            if sub_xmls and not os.path.exists(main_limitless_xml):
                try:
                    import shutil
                    shutil.copy2(sub_xmls[0], main_limitless_xml)
                except Exception as _sx_err:
                    sx_log.swallowed("main.get_content_xml_paths", _sx_err)
            # Conversely, if main_limitless_xml exists, ensure all sub profile folders have it synchronized
            elif os.path.exists(main_limitless_xml):
                for s_xml in sub_xmls:
                    if not os.path.exists(s_xml):
                        try:
                            import shutil
                            shutil.copy2(main_limitless_xml, s_xml)
                        except Exception as _sx_err:
                            sx_log.swallowed("main.get_content_xml_paths", _sx_err)

            for s_xml in sub_xmls:
                _add_path(s_xml)
            _add_path(main_limitless_xml)

        # 2. MSFS 2024 Steam - Dynamically discover user profile folder
        if os.path.exists(msfs24_steam):
            try:
                for item in os.listdir(msfs24_steam):
                    sub = os.path.join(msfs24_steam, item)
                    if os.path.isdir(sub):
                        sub_xml = os.path.join(sub, 'Content.xml')
                        if os.path.exists(sub_xml):
                            _add_path(sub_xml)
            except Exception:
                pass
            _add_path(os.path.join(msfs24_steam, 'Content.xml'))

    if target_sim in ('2020', 'all'):
        # 3. MSFS 2020 Store & Steam
        _add_path(msfs20_store_xml)
        _add_path(msfs20_steam_xml)

    # 4. Dynamically discover Content.xml relative to enabled Community/Packages scan_paths (respecting target_sim)
    try:
        st_data = get_settings()
        for sp_cfg in st_data.get('scan_paths', []):
            if not isinstance(sp_cfg, dict) or not sp_cfg.get('enabled', True):
                continue
            sp_dir = sp_cfg.get('path', '')
            if not sp_dir or not os.path.exists(sp_dir):
                continue
            for cand_root in [os.path.dirname(sp_dir), os.path.dirname(os.path.dirname(sp_dir))]:
                if not cand_root or not os.path.isdir(cand_root):
                    continue
                c_xml = os.path.join(cand_root, 'Content.xml')
                if os.path.exists(c_xml):
                    is_20_cand = is_content_xml_2020(c_xml)
                    if target_sim == 'all' or (target_sim == '2020' and is_20_cand) or (target_sim == '2024' and not is_20_cand):
                        _add_path(c_xml)
                if target_sim != '2020':
                    try:
                        for sub_item in os.listdir(cand_root):
                            sub_dir = os.path.join(cand_root, sub_item)
                            if os.path.isdir(sub_dir) and sub_item not in ('Packages', 'PC', '$PC$', 'ModelLibCache', 'SceneryIndexes', 'SimObjects', 'Community', 'Official', 'StreamedPackages'):
                                sub_c_xml = os.path.join(sub_dir, 'Content.xml')
                                if os.path.exists(sub_c_xml) and not is_content_xml_2020(sub_c_xml):
                                    _add_path(sub_c_xml)
                    except Exception:
                        pass
    except Exception:
        pass

    return paths


def get_existing_content_xml_paths(sim_version=None):
    return [p for p in get_content_xml_paths(sim_version=sim_version) if os.path.exists(p)]

def get_content_xml_path(sim_version=None):
    global _CACHED_CONTENT_XML_PATH, _CACHED_CONTENT_XML_SIM
    eff_sim = str(sim_version or '').strip().lower() or get_active_sim()
    if _CACHED_CONTENT_XML_PATH and _CACHED_CONTENT_XML_SIM == eff_sim and os.path.exists(_CACHED_CONTENT_XML_PATH):
        return _CACHED_CONTENT_XML_PATH

    paths = get_content_xml_paths(sim_version=eff_sim)
    for p in paths:
        if os.path.exists(p):
            _CACHED_CONTENT_XML_PATH = p
            _CACHED_CONTENT_XML_SIM = eff_sim
            return p
    _CACHED_CONTENT_XML_PATH = paths[0] if paths else ''
    _CACHED_CONTENT_XML_SIM = eff_sim
    return _CACHED_CONTENT_XML_PATH

def sanitize_msfs_content_xml(sim_version=None):
    """
    Enforces absolute immunity and integrity in MSFS Content.xml files for the active simulator:
    1. Unconditionally restores ANY aircraft, livery, utility, model library, or instrument to active.
    2. Strips any corrupt or invalid .disabled elements.
    3. Removes duplicates.
    """
    content_xml_paths = get_content_xml_paths(sim_version=sim_version)
    for xml_path in content_xml_paths:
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
                name_clean = name[:-9] if name.endswith('.disabled') else name
                if name.lower().endswith('.disabled'):
                    tree.remove(elem)
                    changed = True
                    continue

                if package_fs.is_copy_or_backup_name(name) and not _xml_is_disabled(elem, is_2020=is_2020_xml):
                    tree.remove(elem)
                    changed = True
                    continue

                if is_core_or_library_package(name) or is_core_or_library_package(name_clean):
                    if _xml_is_disabled(elem, is_2020=is_2020_xml) and not _xml_is_system_disabled(elem):
                        elem.set('active', _xml_active_value(True, is_2020=is_2020_xml))
                        changed = True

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
                print(f"[Sanitize] Repaired & ensured immunity in {xml_path}")
        except Exception as e:
            print(f"[Sanitize] Error sanitizing {xml_path}: {e}")

def safe_rename_path(src, dst):
    """
    Renames src to dst. If dst already exists (old .disabled copy, leftover of a crash, manual copy),
    it is MOVED ASIDE to SceneryX_Backups (folders) or <name>.sxold-<date> (files), never deleted.
    See package_fs.safe_rename.
    """
    try:
        return package_fs.safe_rename(src, dst)
    except Exception as e:
        print(f"Error renaming {src} to {dst}: {e}")
        raise

def disable_physical_package(p_path):
    """Disables a package on disk (folder.disabled, manifest.json.disabled, layout.json.disabled)."""
    if not p_path:
        return p_path

    # HARD IMMUNITY GUARD: Never disable any aircraft, livery, utility, tool or core package
    if is_core_or_library_package(p_path):
        print(f"[IMMUNITY GUARD] Refusing to disable protected package: {p_path}")
        return p_path

    clean_p = p_path[:-9] if p_path.endswith('.disabled') else p_path
    dis_p = clean_p + '.disabled'

    if package_fs.path_exists_any(clean_p):
        # If an older xxx.disabled already exists it is kept aside (SceneryX_Backups), not deleted.
        safe_rename_path(clean_p, dis_p)

    new_p = dis_p
    if os.path.exists(new_p):
        for mf in ['manifest.json', 'layout.json']:
            mf_norm = os.path.join(new_p, mf)
            mf_dis = os.path.join(new_p, mf + '.disabled')
            if os.path.exists(mf_norm):
                safe_rename_path(mf_norm, mf_dis)
    return new_p

def enable_physical_package(p_path):
    """Enables a package on disk (removes .disabled suffix from folder and manifest/layout files)."""
    if not p_path:
        return p_path
    clean_p = p_path[:-9] if p_path.endswith('.disabled') else p_path
    dis_p = clean_p + '.disabled'

    clean_exists = package_fs.path_exists_any(clean_p)
    dis_exists = package_fs.path_exists_any(dis_p)

    if dis_exists:
        if not clean_exists:
            safe_rename_path(dis_p, clean_p)
        else:
            # An active copy is already there: keep it active and leave the disabled copy untouched
            # (it used to be deleted here). The duplicate stays visible to the user as a disabled package.
            print(f"[Enable] {clean_p} is already active; keeping the separate disabled copy {dis_p} as is.")

    new_p = clean_p
    if os.path.exists(new_p):
        for mf in ['manifest.json', 'layout.json']:
            mf_dis = os.path.join(new_p, mf + '.disabled')
            mf_norm = os.path.join(new_p, mf)
            if os.path.exists(mf_dis):
                if os.path.exists(mf_norm):
                    # Both present: the live file wins, the old disabled one is kept as .sxold-<date>.
                    package_fs.move_aside(mf_dis, reason="enable: manifest/layout already active")
                else:
                    safe_rename_path(mf_dis, mf_norm)
    return new_p

def set_package_state_for_icao(p_path, target_icao, should_enable):
    """Enables or disables a package for a specific ICAO, handling multi-airport packages (bgl renaming) and single airport packages."""
    if not p_path:
        return

    # HARD IMMUNITY GUARD: Never alter any aircraft, livery, utility, tool or core package
    if is_core_or_library_package(p_path):
        print(f"[IMMUNITY GUARD] Refusing to alter protected package in set_package_state_for_icao: {p_path}")
        return

    clean_p = p_path[:-9] if p_path.endswith('.disabled') else p_path
    dis_p = clean_p + '.disabled'
    target_dir = clean_p if (os.path.exists(clean_p) or os.path.islink(clean_p) or (hasattr(os.path, 'isjunction') and os.path.isjunction(clean_p))) else (dis_p if (os.path.exists(dis_p) or os.path.islink(dis_p) or (hasattr(os.path, 'isjunction') and os.path.isjunction(dis_p))) else None)
    if not target_dir:
        return

    # Streamed / Asobo / Microsoft base packages must NEVER be renamed physically on disk (managed via Content.xml)
    td_lower = target_dir.lower()
    fn_base_lower = os.path.basename(clean_p).lower()
    if 'streamed' in td_lower or fn_base_lower.startswith(('asobo-', 'microsoft-', 'fs20-asobo-', 'fs24-asobo-', 'fs20-microsoft-', 'fs24-microsoft-', 'fs-base')):
        if should_enable and dis_p and (os.path.exists(dis_p) or os.path.islink(dis_p) or (hasattr(os.path, 'isjunction') and os.path.isjunction(dis_p))):
            enable_physical_package(dis_p)
        return

    # Check if package is potentially a multi-airport bundle
    folder_base = os.path.basename(clean_p).lower()
    is_potential_bundle = any(k in folder_base for k in ['pack', 'bundle', 'airports', 'vfr', 'airfields', 'francevfr', 'fvfr']) or folder_base in SPECIAL_BUNDLE_MAP

    if not is_potential_bundle:
        # Fast path for standard single-airport packages: instant folder rename
        if should_enable:
            enable_physical_package(target_dir)
            # Ensure any internal .bgl.disabled are restored to active .bgl
            if os.path.exists(clean_p):
                for root, dirs, files in os.walk(clean_p):
                    for f in files:
                        if f.lower().endswith('.bgl.disabled'):
                            old_bgl = os.path.join(root, f)
                            safe_rename_path(old_bgl, old_bgl[:-9])
        else:
            disable_physical_package(target_dir)
        return

    icao_l = target_icao.lower() if target_icao else ""
    matching_bgls = []
    other_bgls = []

    if os.path.exists(target_dir):
        for root, dirs, files in os.walk(target_dir):
            dirs[:] = [d for d in dirs if d.lower() not in ('texture', 'textures', 'materiallibs', 'sound', 'modellib', 'html_ui', 'model', 'effects', 'weather', 'visualeffects', 'ai')]
            for f in files:
                f_l = f.lower()
                if f_l.endswith('.bgl') or f_l.endswith('.bgl.disabled'):
                    f_path = os.path.join(root, f)
                    if icao_l and icao_l in f_l:
                        matching_bgls.append(f_path)
                    else:
                        other_bgls.append(f_path)

    if matching_bgls and len(other_bgls) > 0:
        if target_dir.endswith('.disabled'):
            enable_physical_package(target_dir)
            target_dir = clean_p
            matching_bgls = []
            for root, dirs, files in os.walk(target_dir):
                dirs[:] = [d for d in dirs if d.lower() not in ('texture', 'textures', 'materiallibs', 'sound', 'modellib', 'html_ui', 'model', 'effects', 'weather', 'visualeffects', 'ai')]
                for f in files:
                    if icao_l and icao_l in f.lower() and (f.lower().endswith('.bgl') or f.lower().endswith('.bgl.disabled')):
                        matching_bgls.append(os.path.join(root, f))

        for bgl_p in matching_bgls:
            if should_enable:
                if bgl_p.endswith('.bgl.disabled'):
                    new_bgl = bgl_p[:-9]
                    safe_rename_path(bgl_p, new_bgl)
            else:
                if bgl_p.endswith('.bgl'):
                    new_bgl = bgl_p + '.disabled'
                    safe_rename_path(bgl_p, new_bgl)
    else:
        if should_enable:
            enable_physical_package(target_dir)
            if os.path.exists(clean_p):
                for root, dirs, files in os.walk(clean_p):
                    for f in files:
                        if f.lower().endswith('.bgl.disabled'):
                            old_bgl = os.path.join(root, f)
                            safe_rename_path(old_bgl, old_bgl[:-9])
        else:
            disable_physical_package(target_dir)

def update_msfs_content_xml(keep_icaos=None, restore_flight_mode=False, flight_disabled_xml=None, flight_added_xml=None, pre_existing_disabled_xml=None, folder_to_icaos=None, third_party_airport_pkgs=None, all_airports=None, full_reset=False):
    content_xml_paths = get_content_xml_paths()

    if folder_to_icaos is None or third_party_airport_pkgs is None:
        folder_to_icaos, third_party_airport_pkgs = get_folder_to_icaos_map(all_airports)

    def get_package_icaos(pkg_name):
        clean = pkg_name[:-9] if pkg_name.endswith('.disabled') else pkg_name
        clean_lower = clean.lower()
        norm = re.sub(r'^(community|official)?(fs20|fs24)?-?', '', clean_lower)

        icaos = folder_to_icaos.get(clean_lower) or folder_to_icaos.get(norm)
        if icaos:
            return set(icaos)

        # SPECIAL_BUNDLE_MAP check (France VFR and other multi-airport bundles)
        b_icaos = SPECIAL_BUNDLE_MAP.get(clean_lower) or SPECIAL_BUNDLE_MAP.get(norm)
        if b_icaos:
            return set(b_icaos)
        for bk, bv in SPECIAL_BUNDLE_MAP.items():
            if bk in clean_lower or bk in norm:
                return set(bv)

        res = resolve_package_icaos(clean) or resolve_package_icaos(norm)
        if res:
            return set(res)

        m = re.search(r'(?:^|[-_])airport[-_]([a-z0-9]{3,8})([-_]|$)', clean_lower)
        if m and m.group(1).lower() not in ('generic', 'glider', 'common', 'base', 'services'):
            return {m.group(1).upper()}

        # Known Handcrafted / Payware Airport name patterns (Gatwick, Frankfurt, Vancouver, etc.)
        for t_icao, t_words in [
            ('EGKK', ['gatwick', 'egkk']),
            ('EDDF', ['frankfurt', 'eddf']),
            ('CYVR', ['vancouver', 'cyvr']),
            ('LFBD', ['bordeaux', 'merignac', 'lfbd']),
            ('LFML', ['marseille', 'lfml']),
            ('LFKB', ['bastia', 'lfkb'])
        ]:
            if any(w in clean_lower for w in t_words):
                return {t_icao}

        if clean_lower in third_party_airport_pkgs or norm in third_party_airport_pkgs:
            return {'AIRPORT_UNKNOWN'}

        # France VFR generic fallback
        if any(k in clean_lower for k in ['francevfr', 'fvfr']):
            return {'AIRPORT_FRANCEVFR'}

        # General airport indicators
        if any(k in clean_lower for k in ['-airport-', '_airport_', '-airfield-', '-aerodrome-']):
            return {'AIRPORT_UNKNOWN'}

        # Discovery / Bushtrip for non-kept cities
        if any(k in clean_lower for k in ['bushtrip', 'discovery']):
            for t_icao, t_words in [
                ('EGKK', ['gatwick']),
                ('EDDF', ['frankfurt']),
                ('CYVR', ['vancouver'])
            ]:
                if any(w in clean_lower for w in t_words):
                    return {t_icao}

        return set()

    flight_disabled_set = set(flight_disabled_xml or [])
    flight_added_set = set(flight_added_xml or [])
    disabled_xml_packages = set()
    added_xml_packages = set()

    target_icaos = set(k.upper() for k in (keep_icaos or []))

    for xml_path in content_xml_paths:
        if not os.path.exists(xml_path):
            parent_dir = os.path.dirname(xml_path)
            if os.path.isdir(parent_dir):
                for other_p in content_xml_paths:
                    if other_p != xml_path and os.path.exists(other_p):
                        try:
                            import shutil
                            shutil.copy2(other_p, xml_path)
                            break
                        except Exception as _sx_err:
                            sx_log.swallowed("main.update_msfs_content_xml", _sx_err)
            if not os.path.exists(xml_path):
                continue
        try:
            import xml.etree.ElementTree as ET
            with open(xml_path, 'r', encoding='utf-8', errors='ignore') as f:
                content = f.read()

            tree = ET.fromstring(content)
            changed = False

            if restore_flight_mode:
                flight_disabled_set_lower = {x.lower() for x in (flight_disabled_xml or [])}
                flight_added_set_lower = {x.lower() for x in (flight_added_xml or [])}
                pre_existing_xml_lower = {x.lower() for x in (pre_existing_disabled_xml or [])}
                all_conflict_sec_lower = _get_enforced_conflict_secondary_packages_lower(airports_cache=all_airports)
                all_conflict_norm_lower = {re.sub(r'^(community|official)?(fs20|fs24)?-?', '', k) for k in all_conflict_sec_lower}

                for elem in list(tree.findall('Package')):
                    name = elem.get('name', '')
                    name_clean = name[:-9] if name.endswith('.disabled') else name
                    name_lower = name.lower()
                    name_clean_lower = name_clean.lower()
                    name_norm = re.sub(r'^(community|official)?(fs20|fs24)?-?', '', name_clean_lower)

                    # Remove any spurious .disabled entries or packages temporarily added by flight mode
                    if name_lower.endswith('.disabled') or name_lower in flight_added_set_lower or name_clean_lower in flight_added_set_lower:
                        tree.remove(elem)
                        changed = True
                        continue

                    # STRICT SAFEGUARD: Never re-enable enforced secondary conflicting packages or pre-existing disabled packages
                    if name_clean_lower in all_conflict_sec_lower or name_norm in all_conflict_norm_lower:
                        continue
                    if not full_reset and (name_lower in pre_existing_xml_lower or name_clean_lower in pre_existing_xml_lower):
                        continue

                    # Re-enable all scenery packages using native Content.xml dialect
                    is_2020_xml = is_content_xml_2020(xml_path)
                    if _xml_is_disabled(elem, is_2020=is_2020_xml) and not _xml_is_system_disabled(elem):
                        elem.set('active', _xml_active_value(True, is_2020=is_2020_xml))
                        changed = True

                # Always guarantee all aircraft, liveries, instruments and core tools are active
                is_2020_xml = is_content_xml_2020(xml_path)
                for elem in tree.findall('Package'):
                    name = elem.get('name', '')
                    if is_core_or_library_package(name):
                        if _xml_is_disabled(elem, is_2020=is_2020_xml) and not _xml_is_system_disabled(elem):
                            elem.set('active', _xml_active_value(True, is_2020=is_2020_xml))
                            changed = True
            else:
                is_2020_xml = is_content_xml_2020(xml_path)
                seen_xml_names = set()
                for elem in tree.findall('Package'):
                    name = elem.get('name', '')
                    clean_lower = (name[:-9] if name.endswith('.disabled') else name).lower()
                    seen_xml_names.add(clean_lower)
                    norm = re.sub(r'^(community|official)?(fs20|fs24)?-?', '', clean_lower)
                    seen_xml_names.add(norm)

                    # STRICT IMMUNITY: Never touch or disable aircraft, liveries, instruments or tools
                    if is_core_or_library_package(name):
                        if _xml_is_disabled(elem, is_2020=is_2020_xml) and not _xml_is_system_disabled(elem):
                            elem.set('active', _xml_active_value(True, is_2020=is_2020_xml))
                            changed = True
                        continue

                    pkg_icaos = get_package_icaos(name)
                    if pkg_icaos:
                        is_keep = any(k in target_icaos for k in pkg_icaos)
                        if not is_keep:
                            if not _xml_is_disabled(elem, is_2020=is_2020_xml):
                                elem.set('active', _xml_active_value(False, is_2020=is_2020_xml))
                                disabled_xml_packages.add(name)
                                changed = True
                        else:
                            all_conflict_sec_lower = _get_enforced_conflict_secondary_packages_lower(airports_cache=all_airports)
                            all_conflict_norm_lower = {re.sub(r'^(community|official)?(fs20|fs24)?-?', '', k) for k in all_conflict_sec_lower}
                            if _xml_is_disabled(elem, is_2020=is_2020_xml) and not _xml_is_system_disabled(elem) and clean_lower not in all_conflict_sec_lower and norm not in all_conflict_norm_lower:
                                elem.set('active', _xml_active_value(True, is_2020=is_2020_xml))
                                changed = True
                    elif name.endswith('.disabled') and not is_core_or_library_package(name):
                        if not _xml_is_disabled(elem, is_2020=is_2020_xml):
                            elem.set('active', _xml_active_value(False, is_2020=is_2020_xml))
                            disabled_xml_packages.add(name)
                            changed = True

                # Proactive injection: MSFS 2024 streamed/official airport packages on disk not yet in Content.xml
                if all_airports and not is_2020_xml:
                    for ap in all_airports:
                        ap_ic = (ap.get('icao') or '').upper()
                        if not ap_ic or ap_ic in target_icaos:
                            continue
                        for src in ap.get('all_sources', []):
                            fn = src.get('folder_name', '')
                            pkg_p = src.get('package_path', '')
                            if not fn or fn.startswith('msfs-default-'):
                                continue
                            fn_c = (fn[:-9] if fn.endswith('.disabled') else fn).lower()
                            fn_n = re.sub(r'^(community|official)?(fs20|fs24)?-?', '', fn_c)
                            if fn_c not in seen_xml_names and fn_n not in seen_xml_names:
                                if fn_c.startswith(('fs20-', 'fs24-', 'asobo-', 'microsoft-')) and pkg_p and os.path.exists(pkg_p):
                                    if not is_core_or_library_package(fn_c):
                                        ET.SubElement(tree, 'Package', {'name': fn_c, 'active': _xml_active_value(False, is_2020=is_2020_xml)})
                                        seen_xml_names.add(fn_c)
                                        seen_xml_names.add(fn_n)
                                        added_xml_packages.add(fn_c)
                                        changed = True

                # Final immunity sweep: Guarantee ALL aircraft and liveries remain active
                for elem in tree.findall('Package'):
                    name = elem.get('name', '')
                    if is_core_or_library_package(name):
                        if _xml_is_disabled(elem, is_2020=is_2020_xml) and not _xml_is_system_disabled(elem):
                            elem.set('active', _xml_active_value(True, is_2020=is_2020_xml))
                            changed = True

            if changed or not os.path.exists(xml_path):
                # Safeguard: deduplicate packages before saving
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
                print(f"Successfully updated MSFS Content.xml at {xml_path}")
        except Exception as e:
            print(f"Error updating Content.xml at {xml_path}: {e}")

    return disabled_xml_packages, added_xml_packages

AIRPORTS_CACHE = None

def fast_update_airport_cache(icao_target, target_pkg_name=None, toggle_all=False, fix_path_toggled=None, fix_enabled=None):
    global AIRPORTS_CACHE
    if not os.path.exists(OUTPUT_JSON_PATH):
        airports = run_scan()
        AIRPORTS_CACHE = airports
        return airports
    try:
        if AIRPORTS_CACHE is None:
            with open(OUTPUT_JSON_PATH, 'r', encoding='utf-8') as f:
                AIRPORTS_CACHE = json.load(f)
        airports = AIRPORTS_CACHE

        target_ap = None
        for ap in airports:
            if ap.get('icao') == icao_target:
                target_ap = ap
                break

        if not target_ap:
            return run_scan()

        all_srcs = target_ap.get('all_sources', [])

        if target_pkg_name == 'DEFAULT':
            for s in all_srcs:
                if s.get('is_fix_patch') or s.get('is_addon'):
                    continue
                s['is_disabled'] = True
                fn = s.get('folder_name', '')
                s['folder_name'] = fn[:-9] if fn.lower().endswith('.disabled') else fn
        elif target_pkg_name:
            t_raw_clean = target_pkg_name[:-9] if target_pkg_name.lower().endswith('.disabled') else target_pkg_name
            t_is_path = ('\\' in t_raw_clean or '/' in t_raw_clean)
            t_clean = os.path.basename(t_raw_clean) if t_is_path else t_raw_clean
            t_norm = re.sub(r'^(community|official)?(fs20|fs24)?-?', '', t_clean.lower())
            for s in all_srcs:
                if s.get('is_fix_patch') or s.get('is_addon'):
                    continue
                fn = s.get('folder_name', '')
                fn_clean = fn[:-9] if fn.lower().endswith('.disabled') else fn
                fn_norm = re.sub(r'^(community|official)?(fs20|fs24)?-?', '', fn_clean.lower())
                s['folder_name'] = fn_clean
                p = s.get('package_path', '')
                clean_p = p[:-9] if p and p.endswith('.disabled') else p
                dis_p = clean_p + '.disabled' if clean_p else None

                if t_is_path and clean_p:
                    is_match = (os.path.normcase(os.path.abspath(clean_p)) == os.path.normcase(os.path.abspath(t_raw_clean)))
                else:
                    is_match = (
                        fn_clean.lower() == t_clean.lower() 
                        or fn_norm == t_norm 
                        or (s.get('is_asobo_official') and ('asobo' in t_clean.lower() or 'microsoft' in t_clean.lower()))
                    )

                if is_match:
                    s['is_disabled'] = False
                    if clean_p:
                        s['package_path'] = clean_p
                        if os.path.exists(clean_p):
                            for root, dirs, files in os.walk(clean_p):
                                for f in files:
                                    if f.lower().endswith('.bgl.disabled'):
                                        old_b = os.path.join(root, f)
                                        safe_rename_path(old_b, old_b[:-9])
                else:
                    s['is_disabled'] = True
                    if dis_p and (os.path.exists(dis_p) or os.path.islink(dis_p) or (hasattr(os.path, 'isjunction') and os.path.isjunction(dis_p))):
                        s['package_path'] = dis_p
        elif fix_path_toggled is not None:
            clean_fix_path = fix_path_toggled[:-9] if fix_path_toggled.lower().endswith('.disabled') else fix_path_toggled
            clean_fix_name = os.path.basename(clean_fix_path).lower()
            clean_fix_norm = re.sub(r'^(community|official)?(fs20|fs24)?-?', '', clean_fix_name)
            for s in all_srcs:
                fn = s.get('folder_name', '')
                clean_fn = fn[:-9] if fn.lower().endswith('.disabled') else fn
                clean_fn_norm = re.sub(r'^(community|official)?(fs20|fs24)?-?', '', clean_fn.lower())
                pkg_p = s.get('package_path', '')
                clean_p = pkg_p[:-9] if pkg_p and pkg_p.endswith('.disabled') else pkg_p

                is_this_fix = (
                    clean_fn.lower() == clean_fix_name 
                    or clean_fn_norm == clean_fix_norm
                    or (clean_p and clean_p.lower() == clean_fix_path.lower())
                    or (clean_fix_norm and clean_fn_norm and (clean_fix_norm in clean_fn_norm or clean_fn_norm in clean_fix_norm))
                )
                if is_this_fix:
                    s['is_disabled'] = not fix_enabled
                    s['folder_name'] = clean_fn if fix_enabled else (clean_fn + '.disabled')
                    if clean_p:
                        s['package_path'] = clean_p if fix_enabled else (clean_p + '.disabled')
        else:
            content_xml_path = get_content_xml_path()
            content_xml_status = {}
            if content_xml_path and os.path.exists(content_xml_path):
                try:
                    import xml.etree.ElementTree as ET
                    is_2020_xml = is_content_xml_2020(content_xml_path)
                    tree = ET.parse(content_xml_path)
                    for p in tree.getroot().findall('Package'):
                        p_name = p.get('name', '')
                        p_clean = p_name[:-9] if p_name.lower().endswith('.disabled') else p_name
                        content_xml_status[p_clean.lower()] = is_content_xml_package_active(p, is_2020=is_2020_xml)
                except Exception:
                    pass

            for s in all_srcs:
                is_official = s.get('is_asobo_official') or any(k in (s.get('source_folder', '') or '').lower() for k in ['streamed', 'official']) or any(k in (s.get('folder_name', '') or '').lower() for k in ['asobo-', 'microsoft-'])
                fn = s.get('folder_name', '')
                fn_clean = fn[:-9] if fn.lower().endswith('.disabled') else fn
                p = s.get('package_path', '')
                clean_p = p[:-9] if p and p.endswith('.disabled') else p
                dis_p = clean_p + '.disabled' if clean_p else None

                if is_official:
                    found_in_xml = None
                    for xml_pkg, is_act in content_xml_status.items():
                        if xml_pkg == fn_clean.lower() or xml_pkg in fn_clean.lower() or fn_clean.lower() in xml_pkg:
                            found_in_xml = is_act
                            break
                    if found_in_xml is not None:
                        s['is_disabled'] = not found_in_xml
                        if found_in_xml and dis_p and (os.path.exists(dis_p) or os.path.islink(dis_p)):
                            enable_physical_package(dis_p)
                        continue

                folder_exists = clean_p and os.path.exists(clean_p)
                dis_folder_exists = dis_p and os.path.exists(dis_p)

                if dis_folder_exists and not folder_exists:
                    s['is_disabled'] = True
                    s['package_path'] = dis_p
                elif folder_exists:
                    s['package_path'] = clean_p
                    icao_l = icao_target.lower()
                    has_act_bgl = False
                    has_dis_bgl = False
                    for root, dirs, files in os.walk(clean_p):
                        for f in files:
                            f_l = f.lower()
                            if icao_l in f_l:
                                if f_l.endswith('.bgl'):
                                    has_act_bgl = True
                                elif f_l.endswith('.bgl.disabled'):
                                    has_dis_bgl = True
                    if has_dis_bgl and not has_act_bgl:
                        s['is_disabled'] = True
                    else:
                        s['is_disabled'] = False

        # Recalculate active main scenery packages (excluding Fix/Patch and Addon packages)
        active_primary_installs = [
            s for s in all_srcs 
            if not s.get('is_disabled') and not s.get('is_addon') and not s.get('is_fix_patch')
        ]
        
        # Conflict recalculation: A conflict ONLY exists if 2 or more MAIN sceneries are ACTIVE
        if len(active_primary_installs) > 1:
            target_ap['has_conflict'] = True
            target_ap['conflict_count'] = len(active_primary_installs)
        else:
            target_ap['has_conflict'] = False
            active_sources = [s for s in all_srcs if not s.get('is_disabled')]
            target_ap['conflict_count'] = max(1, len(active_sources))

        # Recalculate primary package & vendor from active sources
        active_sources = [s for s in all_srcs if not s.get('is_disabled')]
        main_active = [s for s in active_sources if not s.get('is_fix_patch') and not s.get('is_addon')]
        if main_active:
            primary = main_active[0]

            target_ap['package_name'] = primary['folder_name']
            target_ap['package_path'] = primary.get('package_path', '')
            target_ap['source_folder'] = primary.get('source_folder', '')
            target_ap['match_source'] = primary.get('match_source', '')
            target_ap['version'] = primary.get('version', '')

            custom_prices = load_custom_prices()
            user_override_cat = None
            if icao_target in custom_prices:
                val = custom_prices[icao_target]
                if isinstance(val, dict) and val.get('category'):
                    user_override_cat = val['category']

            if user_override_cat == 'Payware':
                target_ap['vendor'] = primary.get('vendor', 'Unknown')
                target_ap['pricing_type'] = "Payware"
                target_ap['is_payware'] = True
                target_ap['is_asobo_official'] = False
                for s in all_srcs:
                    s['pricing_type'] = "Payware"
                    s['is_payware'] = True
            elif user_override_cat in ['Freeware', 'Freeware / Flightsim.to']:
                target_ap['vendor'] = primary.get('vendor', 'Unknown')
                target_ap['pricing_type'] = "Freeware / Flightsim.to"
                target_ap['is_payware'] = False
                target_ap['is_asobo_official'] = False
                for s in all_srcs:
                    s['pricing_type'] = "Freeware / Flightsim.to"
                    s['is_payware'] = False
            elif primary.get('is_payware'):
                target_ap['vendor'] = primary.get('vendor', 'Unknown')
                target_ap['pricing_type'] = "Payware"
                target_ap['is_payware'] = True
                target_ap['is_asobo_official'] = False
            elif primary.get('is_asobo_official') or primary.get('pricing_type') == 'Asobo' or primary.get('vendor') == 'Microsoft / Asobo':
                target_ap['vendor'] = "Microsoft / Asobo"
                target_ap['pricing_type'] = "Asobo"
                target_ap['is_payware'] = False
                target_ap['is_asobo_official'] = True
            else:
                target_ap['vendor'] = primary.get('vendor', 'Unknown')
                target_ap['pricing_type'] = primary.get('pricing_type', 'Freeware / Flightsim.to')
                target_ap['is_payware'] = primary.get('is_payware', False)
                target_ap['is_asobo_official'] = False
            target_ap['is_disabled'] = False

            price_val, is_cust = get_estimated_price(
                icao_target,
                primary.get('folder_name', ''),
                target_ap.get('vendor', ''),
                target_ap.get('pricing_type', ''),
                target_ap.get('english_type', ''),
                target_ap.get('is_asobo_official', False),
                custom_prices
            )
            target_ap['price_eur'] = price_val
            target_ap['is_custom_price'] = is_cust
        else:
            target_ap['package_name'] = "Default MSFS Base Airport"
            target_ap['vendor'] = "Microsoft / Asobo"
            target_ap['pricing_type'] = "Default"
            target_ap['is_payware'] = False
            target_ap['is_asobo_official'] = False
            target_ap['is_disabled'] = False
            target_ap['price_eur'] = 0.0
            target_ap['is_custom_price'] = False

        tmp_path = OUTPUT_JSON_PATH + '.tmp'
        with open(tmp_path, 'w', encoding='utf-8') as f:
            json.dump(airports, f, ensure_ascii=False)
        try:
            os.replace(tmp_path, OUTPUT_JSON_PATH)
        except Exception:
            if os.path.exists(OUTPUT_JSON_PATH):
                os.remove(OUTPUT_JSON_PATH)
            os.rename(tmp_path, OUTPUT_JSON_PATH)

        AIRPORTS_CACHE = airports
        try:
            Api._invalidate_scenery_caches()
        except Exception:
            pass
        import threading
        threading.Thread(target=sync_library_snapshot, args=(airports,), daemon=True).start()
        return airports
    except Exception as e:
        print("Error fast updating cache:", e)
        return run_scan()

def sync_library_snapshot(airports):
    try:
        current_snapshot = build_library_snapshot(airports)
        with open(SNAPSHOT_JSON_PATH, 'w', encoding='utf-8') as f:
            json.dump(current_snapshot, f, indent=2, ensure_ascii=False)
    except Exception as e:
        print("Error syncing library snapshot:", e)

def bring_window_to_front(window_title="SceneryX"):
    try:
        import ctypes
        hwnd = ctypes.windll.user32.FindWindowW(None, window_title)
        if hwnd:
            ctypes.windll.user32.ShowWindow(hwnd, 9)  # SW_RESTORE
            ctypes.windll.user32.SetForegroundWindow(hwnd)
    except Exception:
        pass

shared_splash_state = {
    "percent": 10,
    "text": "Scanning MSFS packages & GSX profiles..."
}

class SplashApi:
    def __init__(self, state):
        self._state = state

    def get_splash_state(self):
        return self._state

splash_window = None

def finish_splash_and_reveal_main():
    global splash_window
    import threading
    def _do_switch():
        time.sleep(0.15)
        global splash_window
        print("[Splash] Closing splash screen...", flush=True)
        if splash_window:
            try:
                splash_window.destroy()
            except Exception as e:
                print(f"[Splash] Destroy warning: {e}", flush=True)
            splash_window = None

        main_win = getattr(Api, '_main_window_instance', None)
        print(f"[Main] Revealing main window (instance: {main_win})...", flush=True)
        if main_win:
            try:
                main_win.show()
                main_win.restore()
            except Exception as e:
                print(f"[Main] Show warning: {e}", flush=True)
        bring_window_to_front("SceneryX")
        print("[Main] Transition complete!", flush=True)

    threading.Thread(target=_do_switch, daemon=True).start()

class Api:
    _main_window_instance = None
    _AIRPORTS_JSON_CACHE = None
    _HANGAR_JSON_CACHE = None
    _HANGAR_JSON_CACHE_TS = 0.0
    _HANGAR_STATE_OBJ_CACHE = None
    _LOGBOOK_MEM_CACHE = {}
    _DISPATCH_SEARCH_CACHE = {}
    _DISPATCH_REROLL_DECK_CACHE = {}
    _SCENERY_CACHE_VER = 1
    _HANGAR_CACHE_VER = 1
    _LOGBOOK_CACHE_VER = 1
    _LOGBOOK_INDEXES_ENSURED = False
    _CACHE_LOCK = threading.RLock()

    @classmethod
    def _invalidate_scenery_caches(cls):
        with cls._CACHE_LOCK:
            cls._AIRPORTS_JSON_CACHE = None
            cls._SCENERY_CACHE_VER += 1
            cls._DISPATCH_SEARCH_CACHE.clear()
            cls._DISPATCH_REROLL_DECK_CACHE.clear()
            cls._LOGBOOK_MEM_CACHE.clear()
        try:
            import logbook_db
            logbook_db.invalidate_analytics_caches()
        except Exception:
            pass

    @classmethod
    def _invalidate_hangar_caches(cls, new_state=None, new_json=None):
        with cls._CACHE_LOCK:
            cls._HANGAR_CACHE_VER += 1
            cls._DISPATCH_SEARCH_CACHE.clear()
            cls._DISPATCH_REROLL_DECK_CACHE.clear()
            if new_state is not None and new_json is not None:
                cls._HANGAR_STATE_OBJ_CACHE = new_state
                cls._HANGAR_JSON_CACHE = new_json
                cls._HANGAR_JSON_CACHE_TS = time.time()
            else:
                cls._HANGAR_STATE_OBJ_CACHE = None
                cls._HANGAR_JSON_CACHE = None
                cls._HANGAR_JSON_CACHE_TS = 0.0
        try:
            if hasattr(dispatch_engine, "invalidate_hangar_fast_cache"):
                dispatch_engine.invalidate_hangar_fast_cache()
        except Exception:
            pass

    @classmethod
    def _invalidate_logbook_caches(cls):
        with cls._CACHE_LOCK:
            cls._LOGBOOK_CACHE_VER += 1
            cls._LOGBOOK_MEM_CACHE.clear()
            cls._DISPATCH_REROLL_DECK_CACHE.clear()
        try:
            import logbook_db
            logbook_db.invalidate_analytics_caches()
        except Exception:
            pass

    @classmethod
    def _get_logbook_db_mtime(cls):
        try:
            import logbook_db
            p = logbook_db.get_default_logbook_path()
            return os.path.getmtime(p) if (p and os.path.exists(p)) else 0.0
        except Exception:
            return 0.0

    @staticmethod
    def _daily_logbook_backup():
        """One logbook copy per day in %APPDATA%\\SceneryX\\logbook_backups (14 kept)."""
        try:
            import logbook_backup
            res = logbook_backup.backup_logbook(reason="daily")
            if res.get("status") == "ok":
                print(f"[Logbook] Daily backup written: {res.get('path')}")
        except Exception as e:
            print(f"[Logbook] Daily backup failed: {e}")

    def export_logbook(self, fmt="csv"):
        """Exports the pilot logbook (flights + rotations) to CSV or JSON through a save dialog."""
        try:
            import logbook_backup
            fmt = "json" if str(fmt).lower() == "json" else "csv"
            ext = "." + fmt
            exports_dir = self.get_exports_dir()
            default_fname = f"SceneryX_Logbook_{datetime.now().strftime('%Y-%m-%d')}{ext}"
            try:
                window = webview.windows[0] if getattr(webview, 'windows', None) else None
                if window is not None:
                    result = window.create_file_dialog(
                        webview.SAVE_DIALOG, directory=exports_dir, save_filename=default_fname,
                        file_types=(f'{fmt.upper()} Files (*{ext})', 'All files (*.*)'))
                    if not result:
                        return json.dumps({"status": "cancelled"})
                    file_path = result[0] if isinstance(result, (list, tuple)) else result
                else:
                    file_path = self._get_fallback_export_file_path(default_fname)
            except Exception:
                file_path = self._get_fallback_export_file_path(default_fname)
            if not str(file_path).lower().endswith(ext):
                file_path = f"{file_path}{ext}"
            return json.dumps(logbook_backup.export_logbook(file_path, fmt=fmt), ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def open_logbook_backups_folder(self):
        try:
            import logbook_backup
            d = logbook_backup.default_backup_dir()
            os.makedirs(d, exist_ok=True)
            os.startfile(d)
            return json.dumps({"status": "ok", "path": d}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    @classmethod
    def _ensure_logbook_perf_indexes(cls):
        if cls._LOGBOOK_INDEXES_ENSURED:
            return
        try:
            import sqlite3
            import logbook_db
            db_path = logbook_db.get_default_logbook_path()
            if not db_path or not os.path.exists(db_path):
                logbook_db.init_db(db_path)
            if db_path and os.path.exists(db_path):
                con = sqlite3.connect(db_path, timeout=5.0)
                try:
                    con.execute("PRAGMA journal_mode=WAL;")
                    con.execute("PRAGMA synchronous=NORMAL;")
                    con.execute("PRAGMA temp_store=MEMORY;")
                    for _idx_sql in (
                        "CREATE INDEX IF NOT EXISTS idx_flights_dep_icao ON flights(dep_icao);",
                        "CREATE INDEX IF NOT EXISTS idx_flights_arr_icao ON flights(arr_icao);",
                        "CREATE INDEX IF NOT EXISTS idx_flights_rotation_id ON flights(rotation_id);",
                        "CREATE INDEX IF NOT EXISTS idx_flights_timestamp ON flights(completed_unix_ts DESC);",
                        "CREATE INDEX IF NOT EXISTS idx_rotations_status ON rotations_log(duty_status);",
                    ):
                        try:
                            con.execute(_idx_sql)
                        except Exception:
                            pass
                    con.commit()
                finally:
                    con.close()
                cls._LOGBOOK_INDEXES_ENSURED = True
        except Exception as _ie:
            print(f"[LogbookIndex] Notice: {_ie}")

    @classmethod
    def _compute_scan_dirs_fingerprint(cls, scan_paths_cfg):
        """Fast top-level directory entry + mtime fingerprint (plus each package's manifest/layout dates) to skip redundant startup disk scans when 0 sceneries changed."""
        import hashlib
        h = hashlib.sha1()
        try:
            for cfg in (scan_paths_cfg or []):
                dp = cfg.get("path", "") if isinstance(cfg, dict) else str(cfg or "")
                if not dp or not os.path.isdir(dp):
                    continue
                onestore = os.path.join(dp, "OneStore")
                tdirs = [onestore] if os.path.isdir(onestore) else [dp]
                for td in tdirs:
                    h.update(td.lower().encode("utf-8", errors="ignore"))
                    try:
                        entries = []
                        with os.scandir(td) as it:
                            for e in it:
                                try:
                                    st = e.stat(follow_symlinks=False)
                                    mt = st.st_mtime_ns
                                    # A package updated in place (files replaced inside the folder) does not
                                    # always change the folder date: fold in manifest.json / layout.json too.
                                    if e.is_dir():
                                        for mf in ("manifest.json", "manifest.json.disabled", "layout.json", "layout.json.disabled"):
                                            try:
                                                mst = os.stat(os.path.join(e.path, mf))
                                                mt ^= (mst.st_mtime_ns + mst.st_size)
                                            except OSError:
                                                pass
                                    entries.append((e.name.lower(), mt))
                                except Exception:
                                    entries.append((e.name.lower(), 0))
                        entries.sort()
                        h.update(str(len(entries)).encode("ascii"))
                        for name_l, mt in entries:
                            h.update(name_l.encode("utf-8", errors="ignore"))
                            h.update(str(mt).encode("ascii"))
                    except Exception:
                        pass
            # Also fold Content.xml mtime/size so external MSFS package activations invalidate fast startup cleanly
            try:
                for cxml in (get_existing_content_xml_paths() or []):
                    if cxml and os.path.exists(cxml):
                        cst = os.stat(cxml)
                        h.update(cxml.lower().encode("utf-8", errors="ignore"))
                        h.update(f"{cst.st_size}:{cst.st_mtime_ns}".encode("ascii"))
            except Exception:
                pass
        except Exception:
            return ""
        return h.hexdigest()

    def __init__(self):
        self._scenery_mutation_lock = threading.RLock()
        self._startup_delta = {"added": [], "removed": [], "total_changes": 0}
        self._startup_scanned = False
        self._startup_auto_restore_notice = None
        threading.Thread(target=Api._ensure_logbook_perf_indexes, daemon=True).start()
        threading.Thread(target=Api._daily_logbook_backup, daemon=True).start()
        if not IS_LITE:
            threading.Thread(target=self._auto_sync_installed_ingame_panel, daemon=True).start()
        threading.Thread(target=self._auto_preload_simbrief_ofp, daemon=True).start()

    def _auto_preload_simbrief_ofp(self):
        try:
            flight_perf_tracker.get_simbrief_flight_plan(force_refresh=True)
        except Exception:
            pass
        try:
            self.fetch_simbrief("")
        except Exception:
            pass

    def _auto_sync_installed_ingame_panel(self):
        if IS_LITE:
            return
        try:
            import shutil
            install_paths, purge_paths, has_fs20, has_fs24_only = self._partition_community_paths_for_panel()
            if not install_paths:
                return
            base_dir = getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(__file__)))
            src_dir = os.path.join(base_dir, "sceneryx-ingame-panel")
            if not os.path.exists(src_dir):
                src_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sceneryx-ingame-panel")
            if not os.path.exists(src_dir):
                return
            migrated_or_updated = False
            # Purge any duplicate Community2024 or legacy package sharing the same MSFS Packages VFS root
            for dup_root in purge_paths:
                for dup_name in ("sceneryx-ingame-panel", "wildbill75-sceneryx"):
                    dup_dir = os.path.join(dup_root, dup_name)
                    if os.path.exists(dup_dir):
                        try:
                            shutil.rmtree(dup_dir)
                            migrated_or_updated = True
                        except Exception as _sx_err:
                            sx_log.swallowed("main._auto_sync_installed_ingame_panel", _sx_err)
            for c_path in install_paths:
                legacy_dir = os.path.join(c_path, "wildbill75-sceneryx")
                target_dir = os.path.join(c_path, "sceneryx-ingame-panel")
                had_legacy = os.path.exists(legacy_dir)
                if had_legacy:
                    try:
                        shutil.rmtree(legacy_dir)
                    except Exception as _sx_err:
                        sx_log.swallowed("main._auto_sync_installed_ingame_panel", _sx_err)
                if had_legacy or os.path.exists(os.path.join(target_dir, "manifest.json")) or migrated_or_updated:
                    package_fs.replace_owned_dir(src_dir, target_dir)
                    migrated_or_updated = True
            if migrated_or_updated:
                self._sync_panel_content_xml(has_fs20=has_fs20, has_fs24_only=has_fs24_only)
        except Exception as _sx_err:
            sx_log.swallowed("main._auto_sync_installed_ingame_panel", _sx_err)

    def update_splash_progress(self, percent, text=""):
        global shared_splash_state
        try:
            shared_splash_state["percent"] = percent
            if text:
                shared_splash_state["text"] = text
        except Exception:
            pass
        return json.dumps({"status": "ok"})

    def finish_splash_and_show_main(self):
        try:
            finish_splash_and_reveal_main()
        except Exception as e:
            print(f"[Splash] finish_splash_and_show_main error: {e}")
        return json.dumps({"status": "ok"})

    def minimize_to_tray(self):
        if getattr(self, '_window', None):
            try:
                self._window.hide()
            except Exception:
                pass
        return json.dumps({"status": "success"})

    def restore_from_tray(self):
        if getattr(self, '_window', None):
            try:
                self._window.show()
                self._window.restore()
            except Exception:
                pass
            bring_window_to_front("SceneryX")
        return json.dumps({"status": "success"})

    def generate_bug_report(self, payload_json="{}"):
        try:
            payload = json.loads(payload_json) if isinstance(payload_json, str) else (payload_json or {})
            desc = payload.get("description", "")
            cat = payload.get("category", "General")
            inc_screen = payload.get("include_screenshot", True)
            inc_logs = payload.get("include_logs", True)
            res = flight_bug_reporter.build_bug_report_package(desc, cat, inc_screen, inc_logs)
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"success": False, "error": str(e)}, ensure_ascii=False)

    def get_bug_reporter_status(self):
        try:
            res = flight_bug_reporter.get_bug_reporter_status()
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"error": str(e)}, ensure_ascii=False)

    def preview_bug_report(self, payload_json="{}"):
        try:
            payload = json.loads(payload_json) if isinstance(payload_json, str) else (payload_json or {})
            desc = payload.get("description", "")
            cat = payload.get("category", "General")
            preview = flight_bug_reporter.get_diagnostic_preview(desc, cat)
            return json.dumps({"status": "ok", "preview": preview}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def open_crash_reports_folder(self):
        try:
            res = flight_bug_reporter.open_crash_reports_folder()
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def get_privacy_consent(self):
        """Privacy consent state for the first-launch consent screen and Settings > Privacy."""
        try:
            return json.dumps({"status": "ok", **privacy_consent.summary(get_settings())}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e), "answered": False}, ensure_ascii=False)

    def save_privacy_consent(self, payload_json="{}"):
        """Saves the user's explicit answer: leaderboard sharing and automatic crash reports (both opt-in)."""
        try:
            payload = json.loads(payload_json) if isinstance(payload_json, str) else (payload_json or {})
            lb = payload.get("leaderboard_sharing") is True
            crash = payload.get("auto_send_crash_reports") is True
            save_settings(privacy_consent.consent_settings_patch(lb, crash), partial=True)
            try:
                flight_bug_reporter.add_breadcrumb("SETTINGS", "Privacy consent answered", {
                    "leaderboard_sharing": lb, "auto_send_crash_reports": crash,
                })
            except Exception:
                pass
            if lb:
                try:
                    import leaderboard_sync
                    leaderboard_sync.sync_leaderboard_profile_async()
                except Exception:
                    pass
            return json.dumps({"status": "ok", **privacy_consent.summary(get_settings())}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def delete_leaderboard_data(self):
        """Right to erasure: turns leaderboard sharing off and deletes this PC's row on the global leaderboard."""
        try:
            import leaderboard_sync
            st = get_settings()
            save_settings(privacy_consent.consent_settings_patch(
                False, privacy_consent.crash_reports_allowed(st)), partial=True)
            res = leaderboard_sync.delete_leaderboard_profile()
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "deleted": False, "error": str(e)}, ensure_ascii=False)

    def save_bug_reporter_privacy(self, payload_json="{}"):
        try:
            payload = json.loads(payload_json) if isinstance(payload_json, str) else (payload_json or {})
            auto_send = payload.get("auto_send_crash_reports") is True
            telemetry = payload.get("send_anonymous_telemetry") is True
            save_settings({
                "auto_send_crash_reports": auto_send,
                "send_anonymous_telemetry": telemetry,
                "privacy_consent_version": privacy_consent.CONSENT_VERSION,
            }, partial=True)
            try:
                flight_bug_reporter.add_breadcrumb("SETTINGS", "Updated crash reporting & privacy preferences", {
                    "auto_send_crash_reports": auto_send,
                    "send_anonymous_telemetry": telemetry,
                })
            except Exception:
                pass
            return json.dumps({"status": "ok"}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def simulate_test_bug(self, bug_type="key_error"):
        try:
            res = flight_bug_reporter.simulate_test_bug(bug_type)
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def add_client_breadcrumb(self, action, label, metadata_json=None):
        try:
            meta = json.loads(metadata_json) if metadata_json and isinstance(metadata_json, str) else metadata_json
            flight_bug_reporter.add_breadcrumb(action, label, meta)
            return json.dumps({"status": "ok"})
        except Exception:
            return json.dumps({"status": "error"})

    def log_client_error(self, message, source="", lineno=0, colno=0, stack=""):
        try:
            flight_bug_reporter.log_event("JS_ERROR", f"{message} at {source}:{lineno}:{colno}", {"stack": stack})
            flight_bug_reporter.add_breadcrumb("JS_ERROR", f"{message} ({source}:{lineno})")
            return json.dumps({"status": "ok"})
        except Exception:
            return json.dumps({"status": "error"})

    def _prune_cached_ghost_sources(self, json_path):
        try:
            if not os.path.exists(json_path):
                return None
            with open(json_path, 'r', encoding='utf-8') as f:
                content = f.read()
            if not content or len(content) <= 10:
                return None
            data = json.loads(content)
            if not isinstance(data, list):
                return content
            changed = False
            visits_map = {}
            try:
                visits_map = dispatch_engine.load_scenery_visits() or {}
            except Exception:
                visits_map = {}
            for ap in data:
                if isinstance(ap, dict):
                    ic = str(ap.get('icao') or '').strip().upper()
                    v_entry = visits_map.get(ic) if isinstance(visits_map, dict) else None
                    new_vc = int(v_entry.get('visit_count', 0)) if isinstance(v_entry, dict) else 0
                    new_lv = v_entry.get('last_visited_at') if isinstance(v_entry, dict) else None
                    if ap.get('visit_count') != new_vc or ap.get('last_visited_at') != new_lv:
                        ap['visit_count'] = new_vc
                        ap['last_visited_at'] = new_lv
                        changed = True
                sources = ap.get('all_sources')
                if not isinstance(sources, list) or len(sources) == 0:
                    continue
                valid_sources = []
                for s in sources:
                    if s.get('is_default') or s.get('pricing_type') == 'Default' or str(s.get('folder_name', '')).startswith('msfs-default-'):
                        valid_sources.append(s)
                        continue
                    if s.get('is_asobo_official') or s.get('pricing_type') == 'Asobo':
                        valid_sources.append(s)
                        continue
                    pp = s.get('package_path', '')
                    if pp and os.path.isdir(pp):
                        valid_sources.append(s)
                    else:
                        changed = True
                # Also deduplicate identical (realpath) or identical (clean_folder, vendor, version) sources
                deduped_sources = []
                seen_keys = {}
                for s in valid_sources:
                    if s.get('is_default') or s.get('pricing_type') == 'Default' or str(s.get('folder_name', '')).startswith('msfs-default-'):
                        deduped_sources.append(s)
                        continue
                    pp = s.get('package_path', '')
                    real_k = os.path.normcase(os.path.realpath(pp)) if pp else ''
                    fn_raw = str(s.get('folder_name', '')).strip()
                    if fn_raw.lower().endswith('.disabled'):
                        fn_raw = fn_raw[:-9]
                    fn_raw = re.sub(r'[-_\s.(]+(copy|copie|backup|bak)(\b|\d*|\))*$', '', fn_raw, flags=re.IGNORECASE).strip().lower()
                    sig_k = ('ASOBO_OFFICIAL',) if (s.get('is_asobo_official') or s.get('pricing_type') == 'Asobo') else (fn_raw, str(s.get('vendor', '')).strip().lower(), str(s.get('version', '')).strip().lower())
                    match_idx = seen_keys.get(real_k) if real_k else None
                    if match_idx is None:
                        match_idx = seen_keys.get(sig_k)
                    if match_idx is None:
                        idx_new = len(deduped_sources)
                        deduped_sources.append(s)
                        if real_k:
                            seen_keys[real_k] = idx_new
                        seen_keys[sig_k] = idx_new
                    else:
                        changed = True
                        prev_s = deduped_sources[match_idx]
                        if prev_s.get('is_disabled') and not s.get('is_disabled'):
                            deduped_sources[match_idx] = s
                valid_sources = deduped_sources
                if len(valid_sources) != len(sources) and len(valid_sources) > 0:
                    ap['all_sources'] = valid_sources
                    non_fix = [
                        s for s in valid_sources
                        if not s.get('is_default')
                        and s.get('pricing_type') != 'Default'
                        and not s.get('is_fix_patch')
                        and not s.get('is_addon')
                    ]
                    ap['conflict_count'] = len(non_fix) if len(non_fix) > 0 else 1
                    active_non_fix = [s for s in non_fix if not s.get('is_disabled')]
                    ap['has_conflict'] = len(active_non_fix) > 1
            if reconcile_cached_addons_metadata(data):
                changed = True
            if changed:
                new_content = json.dumps(data, separators=(',', ':'), ensure_ascii=False)
                with open(json_path, 'w', encoding='utf-8') as f:
                    f.write(new_content)
                return new_content
            return content
        except Exception:
            return None

    def get_airports(self):
        settings = get_settings()
        disclaimer_accepted = settings.get("disclaimer_accepted", False)

        if not disclaimer_accepted:
            # First launch before Terms of Use accepted: don't auto-scan yet, return empty
            self._startup_delta = {"added": [], "removed": [], "total_changes": 0}
            return json.dumps([], ensure_ascii=False)

        global AIRPORTS_CACHE

        # Mini-Batch 16F: Instant O(1) RAM cache hit on subsequent calls in the same session (<1ms vs 409ms!)
        if self._startup_scanned and self._startup_delta is not None and Api._AIRPORTS_JSON_CACHE:
            return Api._AIRPORTS_JSON_CACHE

        if self._startup_scanned and self._startup_delta is not None and os.path.exists(OUTPUT_JSON_PATH):
            pruned = self._prune_cached_ghost_sources(OUTPUT_JSON_PATH)
            if pruned and len(pruned) > 100:
                Api._AIRPORTS_JSON_CACHE = pruned
                return pruned

        def _launch_bg_warmups(raw_json_for_mem=None):
            def _bg_warmup_all():
                global AIRPORTS_CACHE
                try:
                    if raw_json_for_mem and AIRPORTS_CACHE is None:
                        parsed = json.loads(raw_json_for_mem)
                        if isinstance(parsed, list) and parsed:
                            AIRPORTS_CACHE = parsed
                except Exception:
                    pass
                if not IS_LITE:
                    try:
                        st = hangar_scanner.get_or_scan_hangar_state(force_rescan=False)
                        if isinstance(st, dict):
                            st["is_lite"] = IS_LITE
                            Api._HANGAR_STATE_OBJ_CACHE = st
                            Api._HANGAR_JSON_CACHE = json.dumps(st, ensure_ascii=False)
                            Api._HANGAR_JSON_CACHE_TS = time.time()
                    except Exception as _he:
                        print(f"[HangarScanner] Background startup warm-up warning: {_he}")
                    try:
                        dispatch_engine._load_static_databases()
                    except Exception:
                        pass
            threading.Thread(target=_bg_warmup_all, daemon=True).start()

        auto_scan = settings.get("auto_scan_on_startup", True)
        scan_paths_cfg = settings.get("scan_paths", [])
        dir_fp = Api._compute_scan_dirs_fingerprint(scan_paths_cfg) if scan_paths_cfg else ""
        saved_fp = str(settings.get("_last_scan_dir_fingerprint") or "")

        # Mini-Batch 16F Fast Startup Path: if OUTPUT_JSON_PATH exists and top-level scan folders have ZERO changes,
        # skip the blocking 3.6s full disk run_scan() and serve cached JSON immediately!
        if os.path.exists(OUTPUT_JSON_PATH) and dir_fp and saved_fp == dir_fp:
            try:
                with open(OUTPUT_JSON_PATH, 'r', encoding='utf-8') as f:
                    cached_content = f.read()
                if cached_content and len(cached_content) > 100:
                    Api._AIRPORTS_JSON_CACHE = cached_content
                    self._startup_delta = {"added": [], "removed": [], "total_changes": 0}
                    self._startup_scanned = True
                    _launch_bg_warmups(cached_content)
                    return cached_content
            except Exception as _ce:
                print(f"[FastStartup] Cached airports read fallback: {_ce}")

        if auto_scan:
            _launch_bg_warmups(None)
            airports = run_scan()
            AIRPORTS_CACHE = airports
            self._startup_delta = compute_scan_delta(airports, update_snapshot=True)
            self._startup_scanned = True
            post_dir_fp = Api._compute_scan_dirs_fingerprint(scan_paths_cfg) if scan_paths_cfg else dir_fp
            if post_dir_fp:
                try:
                    save_settings({"_last_scan_dir_fingerprint": post_dir_fp}, partial=True)
                except Exception as _sx_err:
                    sx_log.swallowed("main.get_airports", _sx_err)
            if os.path.exists(OUTPUT_JSON_PATH):
                try:
                    with open(OUTPUT_JSON_PATH, 'r', encoding='utf-8') as f:
                        raw_str = f.read()
                    if raw_str and len(raw_str) > 100:
                        Api._AIRPORTS_JSON_CACHE = raw_str
                        return raw_str
                except Exception:
                    pass
            raw_str = json.dumps(airports, separators=(',', ':'), ensure_ascii=False)
            Api._AIRPORTS_JSON_CACHE = raw_str
            return raw_str

        if os.path.exists(OUTPUT_JSON_PATH):
            try:
                content = self._prune_cached_ghost_sources(OUTPUT_JSON_PATH)
                if content and len(content) > 10:
                    Api._AIRPORTS_JSON_CACHE = content
                    self._startup_delta = {"added": [], "removed": [], "total_changes": 0}
                    self._startup_scanned = True
                    _launch_bg_warmups(content)
                    return content
            except Exception as e:
                print("Error reading cached installed_airports.json, performing fresh scan:", e)

        airports = run_scan()
        AIRPORTS_CACHE = airports
        self._startup_delta = compute_scan_delta(airports, update_snapshot=True)
        self._startup_scanned = True
        if dir_fp:
            try:
                save_settings({"_last_scan_dir_fingerprint": dir_fp}, partial=True)
            except Exception as _sx_err:
                sx_log.swallowed("main.get_airports", _sx_err)
        if os.path.exists(OUTPUT_JSON_PATH):
            try:
                with open(OUTPUT_JSON_PATH, 'r', encoding='utf-8') as f:
                    raw_str = f.read()
                if raw_str and len(raw_str) > 100:
                    Api._AIRPORTS_JSON_CACHE = raw_str
                    return raw_str
            except Exception:
                pass
        raw_str = json.dumps(airports, separators=(',', ':'), ensure_ascii=False)
        Api._AIRPORTS_JSON_CACHE = raw_str
        return raw_str

    def initial_scan(self):
        """
        Runs the first-time scan right after the user accepts the Terms of Use.
        Builds the baseline library_snapshot.json and saves installed_airports.json.
        """
        global AIRPORTS_CACHE
        airports = run_scan()
        AIRPORTS_CACHE = airports
        Api._invalidate_scenery_caches()
        Api._AIRPORTS_JSON_CACHE = json.dumps(airports, separators=(',', ':'), ensure_ascii=False)
        try:
            st = get_settings()
            fp = Api._compute_scan_dirs_fingerprint(st.get("scan_paths", []))
            if fp:
                st["_last_scan_dir_fingerprint"] = fp
                save_settings(st)
        except Exception as _sx_err:
            sx_log.swallowed("main.initial_scan", _sx_err)
        current_snapshot = build_library_snapshot(airports)
        try:
            with open(SNAPSHOT_JSON_PATH, 'w', encoding='utf-8') as f:
                json.dump(current_snapshot, f, separators=(',', ':'), ensure_ascii=False)
        except Exception as e:
            print("Error saving initial library snapshot:", e)
        self._startup_delta = {"added": [], "removed": [], "total_changes": 0}
        self._startup_scanned = True
        return json.dumps({"airports": airports, "delta": self._startup_delta}, separators=(',', ':'), ensure_ascii=False)

    def get_startup_delta(self):
        delta = getattr(self, '_startup_delta', None)
        if not delta or not isinstance(delta, dict):
            delta = {"added": [], "removed": [], "total_changes": 0}
        return json.dumps(delta, ensure_ascii=False)

    def get_world_airport_coords(self):
        try:
            if hasattr(Api, '_CACHED_WORLD_AIRPORT_COORDS') and Api._CACHED_WORLD_AIRPORT_COORDS is not None:
                return Api._CACHED_WORLD_AIRPORT_COORDS

            AIRPORTS_DB_CACHE, _, _ = load_airport_database()
            coords = {}
            for icao, ap in AIRPORTS_DB_CACHE.items():
                coords[icao] = {
                    'lat': ap.get('lat', 0.0),
                    'lon': ap.get('lon', 0.0),
                    'name': ap.get('name', ''),
                    'city': ap.get('city', ''),
                    'country': ap.get('country', ''),
                    'type': ap.get('type', 'airport')
                }
            if "EDDT" not in coords:
                coords["EDDT"] = {
                    'lat': 52.5597,
                    'lon': 13.2877,
                    'name': 'Berlin Tegel Airport',
                    'city': 'Berlin',
                    'country': 'Germany',
                    'type': 'large_airport'
                }
            Api._CACHED_WORLD_AIRPORT_COORDS = json.dumps(coords, separators=(',', ':'), ensure_ascii=False)
            return Api._CACHED_WORLD_AIRPORT_COORDS
        except Exception as e:
            print("Error returning world_airport_coords:", e)
            return json.dumps({})

    def get_airport_runways(self, icao):
        try:
            if not hasattr(Api, '_RUNWAYS_CACHE') or Api._RUNWAYS_CACHE is None:
                runways_path = get_resource_file_path("airport_runways.json")
                if os.path.exists(runways_path):
                    with open(runways_path, 'r', encoding='utf-8') as f:
                        Api._RUNWAYS_CACHE = json.load(f)
                else:
                    Api._RUNWAYS_CACHE = {}
            icao_clean = (icao or '').strip().upper()
            return json.dumps(Api._RUNWAYS_CACHE.get(icao_clean, []))
        except Exception as e:
            print("Error in get_airport_runways:", e)
            return json.dumps([])

    def get_live_airport_wind(self, icao, lat=0.0, lon=0.0):
        """Fetches live surface wind and active ATIS runway assignments using free public aviation APIs (NOAA METAR, VATSIM ATIS, Open-Meteo fallback)."""
        try:
            icao_clean = (icao or '').strip().upper()
            if not icao_clean:
                return json.dumps({"icao": "", "wdir": None, "wspd": 0, "source": "none"})

            now = time.time()
            if not hasattr(Api, '_LIVE_WIND_CACHE'):
                Api._LIVE_WIND_CACHE = {}

            cached = Api._LIVE_WIND_CACHE.get(icao_clean)
            if cached and (now - cached.get('ts', 0)) < 600:
                return json.dumps(cached['data'])

            result = {
                "icao": icao_clean,
                "wdir": None,
                "wspd": 0,
                "source": "none",
                "metar": "",
                "atis_dep": [],
                "atis_arr": []
            }

            # 1. Check live NOAA Aviation Weather METAR (100% free, official, fast)
            try:
                url = f"https://aviationweather.gov/api/data/metar?ids={icao_clean}&format=json"
                req = urllib.request.Request(url, headers={"User-Agent": "SceneryX/1.2"})
                with urllib.request.urlopen(req, timeout=2.5) as resp:
                    if resp.status == 200:
                        raw_data = resp.read().decode('utf-8', errors='ignore').strip()
                        if raw_data:
                            metars = json.loads(raw_data)
                            if isinstance(metars, list) and len(metars) > 0:
                                m = metars[0]
                                wdir_val = m.get('wdir')
                                wspd_val = m.get('wspd')
                                raw_ob = str(m.get('rawOb') or '')
                                if isinstance(wdir_val, (int, float)):
                                    result['wdir'] = int(wdir_val)
                                elif isinstance(wdir_val, str) and wdir_val.isdigit():
                                    result['wdir'] = int(wdir_val)
                                if isinstance(wspd_val, (int, float)):
                                    result['wspd'] = int(wspd_val)
                                elif isinstance(wspd_val, str) and wspd_val.isdigit():
                                    result['wspd'] = int(wspd_val)
                                result['metar'] = raw_ob
                                result['source'] = 'METAR'
            except Exception:
                pass

            # 2. Check cached VATSIM Digital ATIS if available (refreshed in background at most every 5 min)
            try:
                if not hasattr(Api, '_VATSIM_ATIS_CACHE'):
                    Api._VATSIM_ATIS_CACHE = {"ts": 0, "by_icao": {}, "fetching": False}

                def _refresh_vatsim_atis():
                    try:
                        Api._VATSIM_ATIS_CACHE["fetching"] = True
                        v_req = urllib.request.Request(
                            "https://data.vatsim.net/v3/vatsim-data.json",
                            headers={"User-Agent": "SceneryX/1.2"}
                        )
                        with urllib.request.urlopen(v_req, timeout=3.0) as v_resp:
                            if v_resp.status == 200:
                                v_json = json.loads(v_resp.read().decode('utf-8', errors='ignore'))
                                by_icao = {}
                                for atis in (v_json.get('atis') or []):
                                    cs = str(atis.get('callsign') or '').upper()
                                    if len(cs) >= 4:
                                        ap_code = cs[:4]
                                        lines = " ".join(atis.get('text_lines') or [])
                                        if lines:
                                            by_icao.setdefault(ap_code, []).append((cs, lines))
                                Api._VATSIM_ATIS_CACHE["by_icao"] = by_icao
                                Api._VATSIM_ATIS_CACHE["ts"] = time.time()
                    except Exception:
                        pass
                    finally:
                        Api._VATSIM_ATIS_CACHE["fetching"] = False

                if (now - Api._VATSIM_ATIS_CACHE.get("ts", 0)) > 300 and not Api._VATSIM_ATIS_CACHE.get("fetching"):
                    threading.Thread(target=_refresh_vatsim_atis, daemon=True).start()

                atis_entries = (Api._VATSIM_ATIS_CACHE.get("by_icao") or {}).get(icao_clean) or []
                if atis_entries:
                    dep_set = []
                    arr_set = []
                    for cs, text in atis_entries:
                        up_txt = text.upper()
                        for m_dep in re.finditer(r'(?:DEP(?:ARTURE|ARTING)?\s+(?:RWY|RUNWAYS?)|RWY\s+FOR\s+DEP(?:ARTURE)?)\s*[:\-]?\s*([0-3]\d[LRC]?(?:\s*(?:/|AND|&|,)\s*[0-3]\d[LRC]?)*)', up_txt):
                            for tok in re.findall(r'[0-3]\d[LRC]?', m_dep.group(1)):
                                if tok not in dep_set:
                                    dep_set.append(tok)
                        for m_arr in re.finditer(r'(?:(?:ARR(?:IVAL|IVING)?|LDG|LANDING)\s+(?:RWY|RUNWAYS?)|(?:ILS|INST|APCH|APPROACH)\s+(?:RWY|RUNWAYS?))\s*[:\-]?\s*([0-3]\d[LRC]?(?:\s*(?:/|AND|&|,)\s*[0-3]\d[LRC]?)*)', up_txt):
                            for tok in re.findall(r'[0-3]\d[LRC]?', m_arr.group(1)):
                                if tok not in arr_set:
                                    arr_set.append(tok)
                    if dep_set:
                        result['atis_dep'] = dep_set
                    if arr_set:
                        result['atis_arr'] = arr_set
            except Exception:
                pass

            # 3. Fallback to Open-Meteo Live 10m Surface Wind if no METAR wind direction is available
            if result['wdir'] is None:
                try:
                    lat_f = float(lat or 0.0)
                    lon_f = float(lon or 0.0)
                    if abs(lat_f) > 0.0001 or abs(lon_f) > 0.0001:
                        om_url = (
                            f"https://api.open-meteo.com/v1/forecast?"
                            f"latitude={lat_f:.4f}&longitude={lon_f:.4f}"
                            f"&current=wind_direction_10m,wind_speed_10m&wind_speed_unit=kn"
                        )
                        om_req = urllib.request.Request(om_url, headers={"User-Agent": "SceneryX/1.2"})
                        with urllib.request.urlopen(om_req, timeout=2.5) as om_resp:
                            if om_resp.status == 200:
                                om_data = json.loads(om_resp.read().decode('utf-8', errors='ignore'))
                                cur = om_data.get('current') or {}
                                wdir_om = cur.get('wind_direction_10m')
                                wspd_om = cur.get('wind_speed_10m')
                                if wdir_om is not None:
                                    result['wdir'] = int(round(float(wdir_om)))
                                if wspd_om is not None:
                                    result['wspd'] = int(round(float(wspd_om)))
                                if result['source'] == 'none':
                                    result['source'] = 'Open-Meteo'
                except Exception:
                    pass

            Api._LIVE_WIND_CACHE[icao_clean] = {'ts': now, 'data': result}
            return json.dumps(result)
        except Exception as e:
            print(f"Error in get_live_airport_wind({icao}):", e)
            return json.dumps({"icao": str(icao or ''), "wdir": None, "wspd": 0, "source": "error"})

    def get_world_airport(self, icao):
        """Returns on-demand synthesized metadata for any default MSFS procedural airport in the world."""
        try:
            from scanner import create_default_procedural_airport
            clean = (icao or '').strip().upper()
            if not clean:
                return json.dumps(None)
            ap = create_default_procedural_airport(clean)
            return json.dumps(ap, ensure_ascii=False)
        except Exception as e:
            print(f"Error in get_world_airport({icao}):", e)
            return json.dumps(None)

    def rescan(self):
        with self._scenery_mutation_lock:
            global AIRPORTS_CACHE
            airports = run_scan()
            AIRPORTS_CACHE = airports
            Api._invalidate_scenery_caches()
            Api._AIRPORTS_JSON_CACHE = json.dumps(airports, separators=(',', ':'), ensure_ascii=False)
            try:
                st = get_settings()
                fp = Api._compute_scan_dirs_fingerprint(st.get("scan_paths", []))
                if fp:
                    st["_last_scan_dir_fingerprint"] = fp
                    save_settings(st)
            except Exception as _sx_err:
                sx_log.swallowed("main.rescan", _sx_err)
            delta = compute_scan_delta(airports, update_snapshot=True)
            self._startup_delta = delta
            try:
                h_state = hangar_scanner.scan_hangar_packages()
                if isinstance(h_state, dict):
                    h_state["is_lite"] = IS_LITE
                    Api._invalidate_hangar_caches(h_state, json.dumps(h_state, ensure_ascii=False))
            except Exception as _he:
                Api._invalidate_hangar_caches()
                print(f"[HangarScanner] Rescan notice: {_he}")
            return json.dumps({"airports": airports, "delta": delta}, separators=(',', ':'), ensure_ascii=False)

    def rescan_packages(self):
        return self.rescan()

    def _extract_simbrief_ofp_briefing(self, data, alternates=None):
        """Extracts a clean, ASCII-safe operational OFP briefing summary for Desktop & VR In-Game Panel."""
        try:
            from datetime import datetime, timezone
            params = data.get("params") if isinstance(data.get("params"), dict) else {}
            general = data.get("general") if isinstance(data.get("general"), dict) else {}
            origin = data.get("origin") if isinstance(data.get("origin"), dict) else {}
            dest = data.get("destination") if isinstance(data.get("destination"), dict) else {}
            aircraft_obj = data.get("aircraft") if isinstance(data.get("aircraft"), dict) else {}
            fuel = data.get("fuel") if isinstance(data.get("fuel"), dict) else {}
            weights = data.get("weights") if isinstance(data.get("weights"), dict) else {}
            times_obj = data.get("times") if isinstance(data.get("times"), dict) else {}
            atc = data.get("atc") if isinstance(data.get("atc"), dict) else {}

            def _safe_int(val, default=0):
                try:
                    return int(round(float(val or 0)))
                except Exception:
                    return default

            t_gen = _safe_int(params.get("time_generated"), 0)
            units_raw = str(params.get("units") or "kgs").strip().lower()
            weight_unit = "LB" if "lb" in units_raw else "KG"
            airac_code = str(params.get("airac") or general.get("airac") or "").strip()

            airline_ic = str(general.get("icao_airline") or "").strip().upper()
            flt_no = str(general.get("flight_number") or "").strip()
            atc_cs = str(atc.get("callsign") or f"{airline_ic}{flt_no}" or "").strip().upper()
            display_flt = f"{airline_ic} {flt_no}".strip() if airline_ic else (flt_no or atc_cs)

            ac_icao = str(aircraft_obj.get("icaocode") or aircraft_obj.get("base_type") or "").strip().upper()
            ac_name = str(aircraft_obj.get("name") or ac_icao or "").strip()
            raw_reg = str(aircraft_obj.get("reg") or "").strip()
            reg = (
                hangar_scanner.format_canonical_registration(raw_reg)
                if raw_reg and hangar_scanner.is_valid_aircraft_registration(raw_reg, allow_unhyphenated_icao=True)
                else raw_reg.upper()
            )

            orig_ic = str(origin.get("icao_code") or "").strip().upper()
            orig_rwy = str(origin.get("plan_rwy") or "").strip().upper()
            dest_ic = str(dest.get("icao_code") or "").strip().upper()
            dest_rwy = str(dest.get("plan_rwy") or "").strip().upper()

            alt_raw = data.get("alternate")
            alt0 = None
            if isinstance(alt_raw, list) and alt_raw:
                alt0 = alt_raw[0] if isinstance(alt_raw[0], dict) else None
            elif isinstance(alt_raw, dict):
                alt0 = alt_raw
            altn_ic = str((alt0 or {}).get("icao_code") or "").strip().upper()
            altn_rwy = str((alt0 or {}).get("plan_rwy") or "").strip().upper()
            altn_list = [a["icao"] for a in (alternates or []) if isinstance(a, dict) and a.get("icao")]
            if not altn_ic and altn_list:
                altn_ic = altn_list[0]

            init_alt_raw = str(general.get("initial_altitude") or "").strip()
            init_alt_ft = _safe_int(init_alt_raw, 0)
            if init_alt_ft >= 1000:
                cruise_fl = f"FL{int(init_alt_ft // 100):03d}"
            else:
                cruise_fl = init_alt_raw or "--"

            ci_val = str(general.get("costindex") or "").strip().upper()
            if not ci_val:
                ci_val = str(general.get("cruise_profile") or "AUTO").strip().upper()

            route_str = str(general.get("route") or atc.get("route") or "").strip()
            route_dist = _safe_int(general.get("route_distance") or general.get("gc_distance"), 0)

            block_fuel = _safe_int(fuel.get("plan_ramp"), 0)
            trip_fuel = _safe_int(fuel.get("enroute_burn"), 0)
            taxi_fuel = _safe_int(fuel.get("taxi"), 0)
            reserve_fuel = _safe_int(
                float(fuel.get("contingency") or 0)
                + float(fuel.get("alternate_burn") or 0)
                + float(fuel.get("reserve") or 0),
                0,
            )

            est_zfw = _safe_int(weights.get("est_zfw"), 0)
            payload = _safe_int(weights.get("payload"), 0)
            est_tow = _safe_int(weights.get("est_tow"), 0)
            est_ldw = _safe_int(weights.get("est_ldw"), 0)
            pax_count = _safe_int(weights.get("pax_count_actual") or weights.get("pax_count"), 0)

            ete_sec = _safe_int(times_obj.get("est_time_enroute"), 0)
            ete_str = f"{ete_sec // 3600}h{(ete_sec % 3600) // 60:02d}" if ete_sec > 0 else "--"
            taxi_in_sec = _safe_int(times_obj.get("taxi_in"), 0)
            taxi_out_sec = _safe_int(times_obj.get("taxi_out"), 0)
            taxi_in_min = int(round(taxi_in_sec / 60.0)) if taxi_in_sec > 0 else 0

            out_epoch = _safe_int(times_obj.get("sched_out") or times_obj.get("est_out"), 0)
            sched_out_utc = ""
            if out_epoch > 1000000000:
                dt_out = datetime.fromtimestamp(out_epoch, tz=timezone.utc)
                sched_out_utc = f"{dt_out.hour:02d}:{dt_out.minute:02d}Z"

            navlog_waypoints = []
            try:
                import flight_remote_server as _frs_nl
                navlog_waypoints = _frs_nl.extract_simbrief_navlog_waypoints(data)
            except Exception:
                navlog_waypoints = []

            return {
                "time_generated": t_gen,
                "units": weight_unit,
                "airac": airac_code,
                "airline_icao": airline_ic,
                "flight_number": flt_no,
                "callsign": atc_cs,
                "display_flight": display_flt,
                "aircraft_icao": ac_icao,
                "aircraft_name": ac_name,
                "registration": reg,
                "orig_icao": orig_ic,
                "orig_rwy": orig_rwy,
                "dest_icao": dest_ic,
                "dest_rwy": dest_rwy,
                "altn_icao": altn_ic,
                "altn_rwy": altn_rwy,
                "altn_list": altn_list,
                "route": route_str,
                "route_distance_nm": route_dist,
                "cruise_fl": cruise_fl,
                "initial_altitude_ft": init_alt_ft,
                "cost_index": ci_val,
                "block_fuel": block_fuel,
                "trip_fuel": trip_fuel,
                "taxi_fuel": taxi_fuel,
                "reserve_fuel": reserve_fuel,
                "est_zfw": est_zfw,
                "payload": payload,
                "est_tow": est_tow,
                "est_ldw": est_ldw,
                "pax_count": pax_count,
                "ete_seconds": ete_sec,
                "ete_str": ete_str,
                "taxi_in_seconds": taxi_in_sec,
                "taxi_in_min": taxi_in_min,
                "taxi_out_seconds": taxi_out_sec,
                "sched_out_utc": sched_out_utc,
                "navlog_waypoints": navlog_waypoints,
            }
        except Exception as e:
            print(f"[SimBrief] Briefing summary parse notice: {e}")
            return {}

    def fetch_simbrief(self, identifier):
        if IS_LITE:
            return json.dumps({"status": "locked", "is_lite": True, "message": "SimBrief Integration is only available in SceneryX Pro."})
        st = get_settings()
        stored_username = str(st.get('simbrief_username', '') or '').strip()
        stored_userid = str(st.get('simbrief_userid', '') or '').strip()

        identifier = str(identifier or '').strip()
        if not identifier:
            identifier = stored_userid or stored_username
        if not identifier:
            return json.dumps({"status": "error", "message": "Identifier empty"})

        known_map = st.get('simbrief_map', {})

        if identifier.isdigit():
            param_str = f"userid={urllib.parse.quote(identifier)}"
            user_id = identifier
            username = stored_username if (stored_username and not stored_username.startswith('vamsys-')) else known_map.get(identifier, '')
        else:
            param_str = f"username={urllib.parse.quote(identifier)}"
            username = identifier
            user_id = stored_userid or known_map.get(identifier.lower(), '')

        url = f"https://www.simbrief.com/api/xml.fetcher.php?{param_str}&json=1"

        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'SceneryX/1.0'})
            with urllib.request.urlopen(req, timeout=8) as resp:
                data = json.loads(resp.read().decode('utf-8'))
                if not isinstance(data, dict) or 'origin' not in data or 'destination' not in data:
                    return json.dumps({"status": "error", "message": "No active flight plan found for this SimBrief account."})

                params = data.get('params', {})
                fetched_uid = str(params.get('user_id', '') or params.get('userid', ''))
                fetched_uname = str(params.get('username', '') or params.get('user_name', ''))
                if fetched_uid:
                    user_id = fetched_uid
                if fetched_uname:
                    username = fetched_uname

                if not username and user_id in known_map:
                    username = known_map[user_id]

                if username and user_id:
                    known_map[user_id] = username
                    known_map[username.lower()] = user_id
                    st['simbrief_map'] = known_map

                st['simbrief_username'] = username
                st['simbrief_userid'] = user_id
                save_settings(st)

                origin_icao = data.get('origin', {}).get('icao_code', '')
                origin_name = data.get('origin', {}).get('name', origin_icao)

                dest_icao = data.get('destination', {}).get('icao_code', '')
                dest_name = data.get('destination', {}).get('name', dest_icao)

                alternates = []
                alt_raw = data.get('alternate')
                if alt_raw:
                    if isinstance(alt_raw, list):
                        for item in alt_raw:
                            if isinstance(item, dict) and item.get('icao_code'):
                                alternates.append({
                                    'icao': item.get('icao_code').upper().strip(),
                                    'name': item.get('name', item.get('icao_code')),
                                    'lat': float(item.get('pos_lat')) if item.get('pos_lat') else None,
                                    'lon': float(item.get('pos_long')) if item.get('pos_long') else None
                                })
                    elif isinstance(alt_raw, dict) and alt_raw.get('icao_code'):
                        alternates.append({
                            'icao': alt_raw.get('icao_code').upper().strip(),
                            'name': alt_raw.get('name', alt_raw.get('icao_code')),
                            'lat': float(alt_raw.get('pos_lat')) if alt_raw.get('pos_lat') else None,
                            'lon': float(alt_raw.get('pos_long')) if alt_raw.get('pos_long') else None
                        })

                for alt_key in ['alternate_2', 'alternate_3', 'alternate_4']:
                    alt_data = data.get(alt_key)
                    if alt_data and isinstance(alt_data, dict) and alt_data.get('icao_code'):
                        alternates.append({
                            'icao': alt_data.get('icao_code').upper().strip(),
                            'name': alt_data.get('name', alt_data.get('icao_code')),
                            'lat': float(alt_data.get('pos_lat')) if alt_data.get('pos_lat') else None,
                            'lon': float(alt_data.get('pos_long')) if alt_data.get('pos_long') else None
                        })

                general = data.get('general', {})
                flight_num = f"{general.get('icao_airline', '')}{general.get('flight_number', '')}".strip()
                route = general.get('route', '')
                aircraft_obj = data.get('aircraft', {}) if isinstance(data.get('aircraft'), dict) else {}
                aircraft = aircraft_obj.get('name', '')
                aircraft_icao = str(aircraft_obj.get('icaocode', '') or aircraft_obj.get('base_type', '') or aircraft).strip().upper()
                cruise_alt_raw = str(general.get('initial_altitude', '') or '').strip()
                if cruise_alt_raw.isdigit() and int(cruise_alt_raw) >= 1000:
                    cruise_fl = f"FL{int(int(cruise_alt_raw) / 100):03d}"
                else:
                    cruise_fl = cruise_alt_raw or "--"
                route_dist = str(general.get('route_distance', '') or general.get('gc_distance', '') or '').strip()
                airac_code = str(params.get('airac', '') or general.get('airac', '') or '').strip()

                waypoints = []
                navlog = data.get('navlog', {})
                fixes = navlog.get('fix', []) if isinstance(navlog, dict) else []
                if isinstance(fixes, dict):
                    fixes = [fixes]
                if isinstance(fixes, list):
                    for fx in fixes:
                        if not isinstance(fx, dict):
                            continue
                        try:
                            f_lat = float(fx.get('pos_lat'))
                            f_lon = float(fx.get('pos_long'))
                            f_ident = str(fx.get('ident', '') or '').strip().upper()
                            f_type = str(fx.get('type', '') or '').strip().lower()
                            if f_ident and f_type != 'apt':
                                waypoints.append({
                                    'ident': f_ident,
                                    'lat': f_lat,
                                    'lon': f_lon,
                                    'type': f_type
                                })
                        except Exception:
                            pass

                all_flight_icaos = [origin_icao, dest_icao] + [a['icao'] for a in alternates]
                all_flight_icaos = list(dict.fromkeys([icao.upper() for icao in all_flight_icaos if icao]))

                times_obj = data.get('times', {}) if isinstance(data.get('times'), dict) else {}
                try:
                    ete_seconds = int(float(times_obj.get('est_time_enroute', 0) or 0))
                except Exception:
                    ete_seconds = 0
                airline_icao_ofp = str(general.get('icao_airline', '') or '').strip().upper()
                raw_ofp_reg = str(aircraft_obj.get('reg', '') or '').strip()
                ofp_reg = hangar_scanner.format_canonical_registration(raw_ofp_reg) if raw_ofp_reg and hangar_scanner.is_valid_aircraft_registration(raw_ofp_reg, allow_unhyphenated_icao=True) else ''
                ofp_airframe_id = str(aircraft_obj.get('internal_id', '') or '').strip()

                ofp_briefing = self._extract_simbrief_ofp_briefing(data, alternates=alternates)

                flight_data = {
                    "origin": {
                        "icao": origin_icao,
                        "name": origin_name,
                        "plan_rwy": ofp_briefing.get("orig_rwy", ""),
                        "lat": float(data.get('origin', {}).get('pos_lat', 0)) if data.get('origin', {}).get('pos_lat') else None,
                        "lon": float(data.get('origin', {}).get('pos_long', 0)) if data.get('origin', {}).get('pos_long') else None
                    },
                    "destination": {
                        "icao": dest_icao,
                        "name": dest_name,
                        "plan_rwy": ofp_briefing.get("dest_rwy", ""),
                        "lat": float(data.get('destination', {}).get('pos_lat', 0)) if data.get('destination', {}).get('pos_lat') else None,
                        "lon": float(data.get('destination', {}).get('pos_long', 0)) if data.get('destination', {}).get('pos_long') else None
                    },
                    "alternates": alternates,
                    "airline_icao": airline_icao_ofp,
                    "flight_number": flight_num,
                    "aircraft": aircraft,
                    "aircraft_icao": aircraft_icao,
                    "registration": ofp_reg,
                    "airframe_id": ofp_airframe_id,
                    "ete_seconds": ete_seconds,
                    "cruise_fl": cruise_fl,
                    "route_distance": route_dist,
                    "airac": airac_code,
                    "waypoints": waypoints,
                    "route": route,
                    "flight_icaos": all_flight_icaos,
                    "time_generated": ofp_briefing.get("time_generated", 0),
                    "ofp_briefing": ofp_briefing,
                    "fetched_at": time.time()
                }
                cross_audit = self._build_simbrief_cross_audit(flight_data)
                flight_data["cross_audit"] = cross_audit

                try:
                    import flight_remote_server as _frs_sb
                    _frs_sb.sync_latest_simbrief_ofp_briefing(ofp_briefing)
                except Exception:
                    pass

                st['latest_simbrief_flight'] = flight_data
                save_settings(st)

                return json.dumps({
                    "status": "success",
                    "username": username,
                    "userid": user_id,
                    "flight": flight_data,
                    "cross_audit": cross_audit
                }, ensure_ascii=False)
        except urllib.error.HTTPError as http_err:
            err_msg = f"SimBrief HTTP {http_err.code}: Unknown Pilot ID or no active OFP generated."
            try:
                err_body = http_err.read().decode('utf-8', errors='ignore')
                err_json = json.loads(err_body)
                sb_stat = err_json.get('fetch', {}).get('status')
                if sb_stat:
                    err_msg = f"SimBrief API ({http_err.code}): {sb_stat}"
            except Exception:
                pass
            return json.dumps({"status": "error", "code": http_err.code, "message": err_msg}, ensure_ascii=False)
        except (urllib.error.URLError, TimeoutError, socket.timeout) as net_err:
            return json.dumps({
                "status": "error",
                "code": "NETWORK_TIMEOUT",
                "message": f"SimBrief connection timeout or network unreachable: {getattr(net_err, 'reason', str(net_err))}"
            }, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": f"Error fetching SimBrief data: {str(e)}"}, ensure_ascii=False)

    def _build_simbrief_cross_audit(self, flight_data):
        """Cross-checks DEP, ARR, and ALTN airports against local Scenery library and GSX profiles."""
        try:
            settings = get_settings()
            gsx_dir = settings.get("gsx_profile_path", get_default_gsx_path())
            installed_airports = []
            if os.path.exists(OUTPUT_JSON_PATH):
                try:
                    with open(OUTPUT_JSON_PATH, 'r', encoding='utf-8') as f:
                        installed_airports = json.load(f)
                except Exception:
                    installed_airports = []
            if not installed_airports:
                try:
                    installed_airports = run_scan()
                except Exception:
                    installed_airports = []

            ap_by_icao = {str(a.get('icao', '')).upper().strip(): a for a in installed_airports if isinstance(a, dict) and a.get('icao')}

            targets = []
            if isinstance(flight_data, dict):
                orig = flight_data.get('origin') or {}
                dest = flight_data.get('destination') or {}
                if orig.get('icao'):
                    targets.append({'role': 'DEP', 'icao': str(orig.get('icao')).upper().strip(), 'name': orig.get('name', '')})
                if dest.get('icao'):
                    targets.append({'role': 'ARR', 'icao': str(dest.get('icao')).upper().strip(), 'name': dest.get('name', '')})
                alts = flight_data.get('alternates') or []
                for idx, alt in enumerate(alts):
                    if isinstance(alt, dict) and alt.get('icao'):
                        role_lbl = 'ALTN' if len(alts) == 1 else f'ALTN {idx + 1}'
                        targets.append({'role': role_lbl, 'icao': str(alt.get('icao')).upper().strip(), 'name': alt.get('name', '')})
            elif isinstance(flight_data, list):
                for item in flight_data:
                    if isinstance(item, dict) and item.get('icao'):
                        targets.append({
                            'role': str(item.get('role', 'APT')).upper().strip(),
                            'icao': str(item.get('icao')).upper().strip(),
                            'name': str(item.get('name', ''))
                        })

            rows = []
            error_count = 0
            warning_count = 0

            for tgt in targets:
                icao = tgt['icao']
                ap = ap_by_icao.get(icao)
                ap_name = (ap.get('city') or ap.get('name') or tgt.get('name') or icao) if ap else (tgt.get('name') or icao)

                if ap:
                    raw_pt = str(ap.get('pricing_type') or 'Default').strip()
                    if raw_pt.lower() == 'payware':
                        category = 'PAYWARE'
                    elif raw_pt.lower() == 'freeware':
                        category = 'FREEWARE'
                    elif raw_pt.lower() == 'asobo':
                        category = 'ASOBO'
                    else:
                        category = 'DEFAULT'

                    sources = ap.get('all_sources') or []
                    active_custom_sources = [
                        s for s in sources
                        if isinstance(s, dict) and not s.get('is_disabled')
                        and not s.get('is_fix_patch')
                        and str(s.get('type', '')).lower() not in ('default', 'asobo', 'msfs default')
                        and str(s.get('pricing_type', '')).lower() not in ('default', 'asobo', 'msfs default')
                    ]
                    has_conflict = bool(ap.get('has_conflict')) or len(active_custom_sources) > 1
                    is_disabled = bool(ap.get('is_disabled', False))

                    if has_conflict:
                        scenery_status = 'CONFLICT'
                        scenery_label = 'SCENERY CONFLICT'
                        scenery_severity = 'error'
                        error_count += 1
                    elif is_disabled:
                        scenery_status = 'DISABLED'
                        scenery_label = 'SCENERY DISABLED'
                        scenery_severity = 'warn'
                        warning_count += 1
                    elif category == 'DEFAULT':
                        scenery_status = 'DEFAULT'
                        scenery_label = 'DEFAULT ACTIVE'
                        scenery_severity = 'ok'
                    else:
                        scenery_status = 'ACTIVE'
                        scenery_label = 'SCENERY ACTIVE'
                        scenery_severity = 'ok'
                else:
                    category = 'DEFAULT'
                    scenery_status = 'DEFAULT'
                    scenery_label = 'DEFAULT MSFS'
                    scenery_severity = 'ok'

                gsx_audit = audit_single_airport_gsx(icao, gsx_dir=gsx_dir, ap=ap)
                gsx_raw = str(gsx_audit.get('status', 'NONE')).upper()
                gsx_files = gsx_audit.get('files') or []
                active_gsx = next((f for f in gsx_files if not f.get('is_disabled')), None)
                gsx_studio = ''
                if active_gsx:
                    gsx_studio = str(active_gsx.get('studio') or active_gsx.get('author') or '').strip().upper()
                has_bundled = bool(gsx_audit.get('bundled_gsx_profile') or (ap and ap.get('bundled_gsx_profile')))

                if gsx_raw == 'MATCHED':
                    gsx_status = 'VALID'
                    gsx_label = f"GSX VALID ({gsx_studio})" if gsx_studio else "GSX VALID"
                    gsx_severity = 'ok'
                elif gsx_raw == 'DUPLICATE':
                    gsx_status = 'DUPLICATE'
                    act_cnt = len([f for f in gsx_files if not f.get('is_disabled')])
                    gsx_label = f"GSX DUPLICATE ({act_cnt} INI)"
                    gsx_severity = 'error'
                    error_count += 1
                elif gsx_raw in ('MISMATCH_STUDIO', 'MISMATCH_VERSION', 'MISMATCH_DEFAULT'):
                    gsx_status = 'MISMATCH'
                    gsx_label = 'GSX MISMATCH'
                    gsx_severity = 'warn'
                    warning_count += 1
                elif gsx_raw == 'DISABLED':
                    gsx_status = 'DISABLED'
                    gsx_label = 'GSX DISABLED'
                    gsx_severity = 'warn'
                    warning_count += 1
                elif gsx_raw == 'ORPHAN':
                    gsx_status = 'ORPHAN'
                    gsx_label = 'GSX ORPHAN'
                    gsx_severity = 'warn'
                    warning_count += 1
                else:
                    # NONE
                    if category in ('PAYWARE', 'FREEWARE'):
                        gsx_status = 'MISSING_CUSTOM'
                        gsx_label = 'BUNDLED GSX UNLINKED' if has_bundled else 'NO GSX PROFILE'
                        gsx_severity = 'warn'
                        warning_count += 1
                    else:
                        gsx_status = 'NONE'
                        gsx_label = 'NO GSX PROFILE'
                        gsx_severity = 'neutral'

                row_has_issue = (scenery_severity in ('warn', 'error')) or (gsx_severity in ('warn', 'error'))
                rows.append({
                    'role': tgt['role'],
                    'icao': icao,
                    'name': str(ap_name).upper(),
                    'category': category,
                    'scenery_status': scenery_status,
                    'scenery_label': scenery_label,
                    'scenery_severity': scenery_severity,
                    'gsx_status': gsx_status,
                    'gsx_label': gsx_label,
                    'gsx_severity': gsx_severity,
                    'has_bundled_gsx': has_bundled,
                    'has_issue': row_has_issue
                })

            issue_count = error_count + warning_count
            all_clear = (issue_count == 0)
            return {
                'all_clear': all_clear,
                'issue_count': issue_count,
                'error_count': error_count,
                'warning_count': warning_count,
                'rows': rows
            }
        except Exception as e:
            print(f"[SimBrief Cross-Audit] Error: {e}")
            return {
                'all_clear': True,
                'issue_count': 0,
                'error_count': 0,
                'warning_count': 0,
                'rows': []
            }

    def audit_simbrief_route(self, payload_json=None):
        """Re-runs the SimBrief / Route Pre-Flight Cross-Audit on demand and returns updated status."""
        try:
            st = get_settings()
            target_data = None
            if payload_json:
                try:
                    target_data = json.loads(payload_json) if isinstance(payload_json, str) else payload_json
                except Exception:
                    target_data = None
            if not target_data:
                target_data = st.get('latest_simbrief_flight') or {}
            audit = self._build_simbrief_cross_audit(target_data)
            if isinstance(st.get('latest_simbrief_flight'), dict) and not payload_json:
                st['latest_simbrief_flight']['cross_audit'] = audit
                save_settings(st)
            return json.dumps({
                "status": "ok",
                "cross_audit": audit
            }, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def resolve_simbrief_conflict(self, icao):
        """
        Resolves Scenery and/or GSX duplicate conflicts for a given airport ICAO from the SimBrief Cross-Audit matrix,
        re-runs the audit, and triggers a frontend callback to refresh the UI and map.
        """
        try:
            target_icao = str(icao or '').strip().upper()
            if not target_icao:
                return json.dumps({"status": "error", "message": "Missing ICAO code"}, ensure_ascii=False)

            all_airports = run_scan()
            ap = next((a for a in all_airports if isinstance(a, dict) and str(a.get('icao') or '').upper() == target_icao), None)
            resolved_actions = []

            if ap:
                sources = ap.get('all_sources') or []
                base_sources = [
                    s for s in sources
                    if isinstance(s, dict) and not s.get('is_disabled') and not s.get('is_fix_patch')
                ]
                if len(base_sources) > 1 or ap.get('has_conflict'):
                    # Prioritize Payware > Freeware > Asobo
                    def _src_rank(s):
                        pt = str(s.get('pricing_type') or s.get('type') or '').lower()
                        if 'payware' in pt or s.get('is_payware'):
                            return 0
                        if 'freeware' in pt:
                            return 1
                        if 'asobo' in pt or s.get('is_asobo_official'):
                            return 2
                        return 3

                    sorted_srcs = sorted(base_sources, key=_src_rank)
                    chosen = sorted_srcs[0] if sorted_srcs else None
                    if chosen:
                        chosen_pkg = (chosen.get('package_path') or '').strip() or (chosen.get('folder_name') or '').strip()
                        if chosen_pkg and hasattr(self, 'select_scenery_option'):
                            self.select_scenery_option(target_icao, chosen_pkg)
                            resolved_actions.append(f"SCENERY:{chosen.get('folder_name') or chosen_pkg}")

            # Also check if there is a duplicate GSX .ini conflict for this ICAO
            try:
                # (was get_gsx_profiles_dir(), which does not exist: this check never ran)
                gsx_dir = get_settings().get("gsx_profile_path") or get_default_gsx_path()
                if gsx_dir and os.path.isdir(gsx_dir):
                    matching_inis = []
                    for fname in os.listdir(gsx_dir):
                        fl = fname.lower()
                        if fl.endswith('.ini') and (fl.startswith(target_icao.lower() + '-') or fl.startswith(target_icao.lower() + '_') or fl == f"{target_icao.lower()}.ini"):
                            full_p = os.path.join(gsx_dir, fname)
                            try:
                                mtime = os.path.getmtime(full_p)
                            except Exception:
                                mtime = 0
                            matching_inis.append((mtime, fname, full_p))
                    if len(matching_inis) > 1:
                        matching_inis.sort(key=lambda x: x[0], reverse=True)
                        for _, fname, full_p in matching_inis[1:]:
                            try:
                                safe_rename_path(full_p, full_p + '.disabled')
                                resolved_actions.append(f"GSX_DISABLED:{fname}")
                            except Exception as _sx_err:
                                sx_log.swallowed("main.resolve_simbrief_conflict", _sx_err)
            except Exception as gsx_err:
                print(f"[SimBrief Resolve GSX] {gsx_err}")

            updated_airports = run_scan()
            st = get_settings()
            latest_sb = st.get('latest_simbrief_flight') or {}
            updated_audit = self._build_simbrief_cross_audit(latest_sb)
            if isinstance(st.get('latest_simbrief_flight'), dict):
                st['latest_simbrief_flight']['cross_audit'] = updated_audit
                save_settings(st)

            result_payload = {
                "status": "ok",
                "icao": target_icao,
                "resolved_actions": resolved_actions,
                "airports": updated_airports,
                "cross_audit": updated_audit
            }
            try:
                if getattr(self, '_window', None):
                    js_arg = json.dumps({"icao": target_icao, "cross_audit": updated_audit}, ensure_ascii=False)
                    self._window.evaluate_js(f"if (window.onBackendSimbriefConflictResolved) window.onBackendSimbriefConflictResolved({js_arg});")
            except Exception:
                pass
            return json.dumps(result_payload, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    # =========================================================================
    # LOADOUT PROFILES ENGINE (DYNAMIC SCENERY GROUP ACTIVATION)
    # =========================================================================

    def _normalize_icao_prefix(self, raw_val):
        """Extracts the clean uppercase ICAO prefix from either 'LF' or 'LF - FRANCE'."""
        if not raw_val:
            return ""
        s = str(raw_val).strip().upper()
        if " - " in s:
            s = s.split(" - ", 1)[0].strip()
        elif "-" in s:
            s = s.split("-", 1)[0].strip()
        return s.replace("*", "").strip()

    def _get_default_loadout_profiles(self):
        eu_isos = [
            "FR", "DE", "GB", "IT", "ES", "NL", "BE", "CH", "AT", "PT", "IE", "NO", "SE", "DK", "FI", "LU", "IS", "MT", "MC", "AD", "SM", "VA", "LI", "GI", "FO", "GL", "PM", "JE", "GG", "IM",
            "PL", "GR", "TR", "RO", "CZ", "HU", "BG", "HR", "SK", "UA", "RS", "SI", "EE", "LV", "LT", "CY", "AL", "BA", "ME", "MK", "XK", "MD", "BY", "GE", "AM", "AZ", "RU"
        ]
        na_isos = ["US", "CA"]
        return [
            {
                "id": "ALL",
                "name": "ALL SCENERIES ACTIVE",
                "is_builtin": True,
                "categories": ["Payware", "Freeware", "Asobo"],
                "prefixes": [],
                "manual_icaos": [],
                "keep_libraries": True
            },
            {
                "id": "NONE_ROUTE_ONLY",
                "name": "NONE (STRICT ROUTE ISOLATION ONLY)",
                "is_builtin": True,
                "categories": [],
                "prefixes": [],
                "manual_icaos": [],
                "keep_libraries": True
            },
            {
                "id": "EU_IFR",
                "name": "EUROPE AIRLINERS",
                "is_builtin": False,
                "categories": ["Payware", "Freeware", "Asobo"],
                "prefixes": eu_isos,
                "manual_icaos": [],
                "keep_libraries": True
            },
            {
                "id": "US_BUSH",
                "name": "NORTH AMERICA (USA & CANADA)",
                "is_builtin": False,
                "categories": ["Payware", "Freeware", "Asobo"],
                "prefixes": na_isos,
                "manual_icaos": [],
                "keep_libraries": True
            },
            {
                "id": "PAYWARE_ONLY",
                "name": "PAYWARE ONLY (GLOBAL)",
                "is_builtin": False,
                "categories": ["Payware"],
                "prefixes": [],
                "manual_icaos": [],
                "keep_libraries": True
            }
        ]

    def _is_sim_running_guard(self):
        """Rapid (~2ms) Win32 Toolhelp32 process check for FlightSimulator2024.exe or FlightSimulator.exe."""
        try:
            if hasattr(flight_rig_optimizer, '_is_msfs_running_now'):
                return bool(flight_rig_optimizer._is_msfs_running_now())
        except Exception:
            pass
        return False

    def _create_ntfs_junction(self, source_dir: str, link_dir: str) -> bool:
        """
        Creates a zero-privilege Windows NTFS Directory Junction (IO_REPARSE_TAG_MOUNT_POINT)
        pointing `link_dir` (inside MSFS Community) to `source_dir` (in the Add-on Library Vault).
        """
        if self._is_sim_running_guard():
            return False
        if not source_dir or not os.path.isdir(source_dir):
            return False
        if is_core_or_library_package(source_dir) or is_core_or_library_package(link_dir):
            return False
        try:
            import _winapi
            if os.path.lexists(link_dir):
                if hasattr(os.path, 'isjunction') and os.path.isjunction(link_dir):
                    os.rmdir(link_dir)
                else:
                    return False  # Never overwrite a real physical folder with a junction
            _winapi.CreateJunction(os.path.abspath(source_dir), os.path.abspath(link_dir))
            return True
        except OSError as os_err:
            print(f"[Loadout NTFS Junction] CreateJunction error ({link_dir} -> {source_dir}): {os_err}")
            return False

    def _remove_ntfs_junction(self, link_dir: str) -> bool:
        """
        Unlinks an NTFS Directory Junction from MSFS Community in O(1) via os.rmdir()
        without deleting any files inside the target source directory.
        """
        if self._is_sim_running_guard():
            return False
        if not link_dir or not os.path.lexists(link_dir):
            return False
        if is_core_or_library_package(link_dir):
            print(f"[IMMUNITY GUARD] Refusing to unlink protected core/aircraft package: {link_dir}")
            return False
        try:
            if (hasattr(os.path, 'isjunction') and os.path.isjunction(link_dir)) or os.path.islink(link_dir):
                os.rmdir(link_dir)
                return True
            return False
        except OSError as os_err:
            print(f"[Loadout NTFS Junction] RemoveJunction error ({link_dir}): {os_err}")
            return False

    def get_loadout_profiles(self):
        try:
            st = get_settings()
            profiles = st.get('loadout_profiles')
            if not isinstance(profiles, list) or len(profiles) == 0:
                profiles = self._get_default_loadout_profiles()
                st['loadout_profiles'] = profiles
                if not st.get('active_loadout_id'):
                    st['active_loadout_id'] = 'ALL'
                save_settings(st)
            else:
                defaults = self._get_default_loadout_profiles()
                defaults_by_id = {d['id']: d for d in defaults}
                changed = False
                if not any(isinstance(p, dict) and p.get('id') == 'ALL' for p in profiles):
                    profiles.insert(0, defaults[0])
                    changed = True
                if not any(isinstance(p, dict) and p.get('id') == 'NONE_ROUTE_ONLY' for p in profiles):
                    profiles.insert(1, defaults[1])
                    changed = True
                # Synchronize built-in and default regional presets with REGION_COUNTRY_MAP ISO codes & all 3 categories
                legacy_eu_px = {"LF", "EG", "ED", "LE", "LI", "LS", "EH", "EB", "LO", "LP", "EK", "EN", "ES", "EF", "EI", "EP", "LG", "LT"}
                legacy_na_px = {"K", "C", "PA", "PH"}
                for p in profiles:
                    if not isinstance(p, dict):
                        continue
                    pid = p.get('id')
                    if pid == 'ALL':
                        p['name'] = 'ALL SCENERIES ACTIVE'
                        p['categories'] = ['Payware', 'Freeware', 'Asobo']
                    elif pid in ('EU_IFR', 'US_BUSH'):
                        if p.get('is_builtin'):
                            p['is_builtin'] = False
                            changed = True
                        cur_px_set = set(p.get('prefixes') or [])
                        if (
                            not cur_px_set
                            or cur_px_set.issubset(legacy_eu_px)
                            or cur_px_set.issubset(legacy_na_px)
                            or (pid == 'EU_IFR' and ('GL' not in cur_px_set or 'PM' not in cur_px_set or 'AX' in cur_px_set or 'ZA' in cur_px_set or 'KM' in cur_px_set))
                            or (pid == 'US_BUSH' and ('GL' in cur_px_set or 'PM' in cur_px_set))
                        ):
                            p['prefixes'] = list(defaults_by_id[pid]['prefixes'])
                            p['categories'] = ['Payware', 'Freeware', 'Asobo']
                            if pid == 'US_BUSH' and p.get('manual_icaos') == ['LFPG', 'EBBR', 'LFRN']:
                                p['manual_icaos'] = []
                            changed = True
                    elif isinstance(p.get('prefixes'), list):
                        norm_px = [self._normalize_icao_prefix(x) for x in p['prefixes'] if self._normalize_icao_prefix(x)]
                        if norm_px != p['prefixes']:
                            p['prefixes'] = norm_px
                            changed = True
                if changed:
                    st['loadout_profiles'] = profiles
                    save_settings(st)

            active_id = st.get('active_loadout_id') or 'ALL'
            if active_id == 'NONE_ROUTE_ONLY':
                active_id = 'ALL'
                st['active_loadout_id'] = 'ALL'
                save_settings(st)
            sim_running = self._is_sim_running_guard()
            return json.dumps({
                "status": "ok",
                "profiles": profiles,
                "active_loadout_id": active_id,
                "is_sim_running": sim_running
            }, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def save_loadout_profile(self, profile_json):
        try:
            if IS_LITE:
                return json.dumps({"status": "locked", "is_lite": True, "message": "Loadout Profiles are only available in SceneryX Pro."})
            prof = json.loads(profile_json) if isinstance(profile_json, str) else profile_json
            if not isinstance(prof, dict):
                return json.dumps({"status": "error", "message": "Invalid profile payload"})

            prof_id = str(prof.get('id') or '').strip()
            prof_name = str(prof.get('name') or 'CUSTOM LOADOUT').strip().upper()
            if not prof_id or prof_id in ('ALL', 'NONE_ROUTE_ONLY'):
                prof_id = 'LOADOUT_' + str(int(time.time() * 1000))

            categories = [str(c).strip() for c in (prof.get('categories') or ['Payware', 'Freeware', 'Asobo']) if str(c).strip()]
            prefixes = []
            for raw_px in (prof.get('prefixes') or []):
                clean_px = self._normalize_icao_prefix(raw_px)
                if clean_px and clean_px not in prefixes:
                    prefixes.append(clean_px)
            manual_icaos = [str(ic).strip().upper() for ic in (prof.get('manual_icaos') or []) if str(ic).strip()]
            keep_libraries = bool(prof.get('keep_libraries', True))

            clean_prof = {
                "id": prof_id,
                "name": prof_name,
                "is_builtin": False,
                "categories": categories,
                "prefixes": prefixes,
                "manual_icaos": manual_icaos,
                "keep_libraries": keep_libraries
            }

            st = get_settings()
            profiles = st.get('loadout_profiles')
            if not isinstance(profiles, list) or len(profiles) == 0:
                profiles = self._get_default_loadout_profiles()

            updated = False
            for idx, existing in enumerate(profiles):
                if isinstance(existing, dict) and existing.get('id') == prof_id:
                    profiles[idx] = clean_prof
                    updated = True
                    break
            if not updated:
                profiles.append(clean_prof)

            st['loadout_profiles'] = profiles
            save_settings(st)

            return json.dumps({
                "status": "ok",
                "profile": clean_prof,
                "profiles": profiles,
                "active_loadout_id": st.get('active_loadout_id') or 'ALL'
            }, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def delete_loadout_profile(self, profile_id):
        try:
            target_id = str(profile_id or '').strip()
            if not target_id or target_id in ('ALL', 'NONE_ROUTE_ONLY'):
                return json.dumps({"status": "error", "message": "Cannot delete built-in profile."})

            st = get_settings()
            profiles = st.get('loadout_profiles') or self._get_default_loadout_profiles()
            profiles = [p for p in profiles if isinstance(p, dict) and p.get('id') != target_id]
            st['loadout_profiles'] = profiles
            if st.get('active_loadout_id') == target_id:
                st['active_loadout_id'] = 'ALL'
            save_settings(st)

            return json.dumps({
                "status": "ok",
                "profiles": profiles,
                "active_loadout_id": st.get('active_loadout_id') or 'ALL'
            }, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def _load_cached_airports_fast(self):
        if os.path.exists(OUTPUT_JSON_PATH):
            try:
                with open(OUTPUT_JSON_PATH, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                if isinstance(data, list) and len(data) > 0:
                    return data
            except Exception:
                pass
        return run_scan()

    def apply_loadout_profile(self, profile_id):
        try:
            if IS_LITE:
                return json.dumps({"status": "locked", "is_lite": True, "message": "Loadout Profiles are only available in SceneryX Pro."})

            if self._is_sim_running_guard():
                return json.dumps({
                    "status": "locked_sim_running",
                    "is_sim_running": True,
                    "message": "MSFS RUNNING - LOADOUT SWITCHING LOCKED FOR SAFETY."
                }, ensure_ascii=False)

            with self._scenery_mutation_lock:
                if self._is_sim_running_guard():
                    return json.dumps({
                        "status": "locked_sim_running",
                        "is_sim_running": True,
                        "message": "MSFS RUNNING - LOADOUT SWITCHING LOCKED FOR SAFETY."
                    }, ensure_ascii=False)

                global AIRPORTS_CACHE
                target_id = str(profile_id or 'ALL').strip()
                st = get_settings()
                profiles = st.get('loadout_profiles') or self._get_default_loadout_profiles()
                scan_paths_cfg = st.get("scan_paths", [])
                all_airports = self._load_cached_airports_fast()
                folder_to_icaos, third_party_airport_pkgs = get_folder_to_icaos_map(all_airports)
                all_conflict_sec_lower = {k.lower() for sec_list in KNOWN_CONFLICT_SECONDARY_PACKAGES.values() for k in sec_list}

                # Merge previously dissociated bundle BGLs from both settings.json and isolation_snapshot.json
                snapshot = load_isolation_snapshot()
                prev_bundle_bgls = []
                if isinstance(snapshot, dict):
                    for pair in snapshot.get('disabled_bundle_bgls', []):
                        if isinstance(pair, (list, tuple)) and len(pair) > 1 and list(pair) not in prev_bundle_bgls:
                            prev_bundle_bgls.append(list(pair))
                for pair in st.get('flight_mode', {}).get('disabled_bundle_bgls', []):
                    if isinstance(pair, (list, tuple)) and len(pair) > 1 and list(pair) not in prev_bundle_bgls:
                        prev_bundle_bgls.append(list(pair))

                for item in prev_bundle_bgls:
                    try:
                        pkg_p = item[0] if isinstance(item, (list, tuple)) else ''
                        b_icao = item[1] if isinstance(item, (list, tuple)) and len(item) > 1 else ''
                        if pkg_p and b_icao:
                            set_package_state_for_icao(pkg_p, b_icao, should_enable=True)
                    except Exception:
                        pass

                # Preserve pre-existing manual exclusions across profile switches
                pre_existing_disabled = []
                pre_existing_disabled_xml = []
                if isinstance(snapshot, dict):
                    pre_existing_disabled = list(snapshot.get('pre_existing_disabled_folders', []))
                    pre_existing_disabled_xml = list(snapshot.get('pre_existing_disabled_xml', []))

                if target_id == 'ALL':
                    for cfg in scan_paths_cfg:
                        dp = cfg.get('path', '')
                        if not dp or not os.path.exists(dp):
                            continue
                        onestore = os.path.join(dp, 'OneStore')
                        target_dirs = [onestore] if os.path.exists(onestore) else [dp]
                        for td in target_dirs:
                            if not os.path.exists(td):
                                continue
                            try:
                                for item in os.listdir(td):
                                    if item.endswith('.disabled'):
                                        item_clean = item[:-9]
                                        item_clean_lower = item_clean.lower()
                                        item_norm = re.sub(r'^(community|official)?(fs20|fs24)?-?', '', item_clean_lower)
                                        if item_clean_lower in all_conflict_sec_lower or item_norm in all_conflict_sec_lower:
                                            continue
                                        dis_p = os.path.join(td, item)
                                        if is_core_or_library_package(dis_p) or is_core_or_library_package(item_clean):
                                            continue
                                        try:
                                            enable_physical_package(dis_p)
                                        except Exception:
                                            pass
                            except Exception:
                                pass

                    update_msfs_content_xml(
                        restore_flight_mode=True,
                        full_reset=True,
                        folder_to_icaos=folder_to_icaos,
                        third_party_airport_pkgs=third_party_airport_pkgs,
                        all_airports=all_airports
                    )
                    clear_isolation_snapshot()

                    total_custom_airports = 0
                    for ap in all_airports:
                        if not isinstance(ap, dict):
                            continue
                        sources = ap.get('all_sources') or []
                        custom_sources = [
                            s for s in sources
                            if isinstance(s, dict)
                            and not s.get('is_fix_patch')
                            and not (s.get('is_default') or s.get('pricing_type') == 'Default' or str(s.get('folder_name', '')).startswith('msfs-default-'))
                        ]
                        raw_pt = str(ap.get('pricing_type') or 'Default').strip().lower()
                        is_custom_ap = bool(custom_sources) or (raw_pt != 'default' and not ap.get('is_default'))
                        if is_custom_ap:
                            total_custom_airports += 1
                            ap['is_disabled'] = False
                            for s in custom_sources:
                                fn_clean = str(s.get('folder_name') or '').lower()
                                if fn_clean.endswith('.disabled'):
                                    fn_clean = fn_clean[:-9]
                                fn_norm = re.sub(r'^(community|official)?(fs20|fs24)?-?', '', fn_clean)
                                if fn_clean not in all_conflict_sec_lower and fn_norm not in all_conflict_sec_lower:
                                    s['is_disabled'] = False

                    try:
                        tmp_path = OUTPUT_JSON_PATH + '.tmp'
                        with open(tmp_path, 'w', encoding='utf-8') as f:
                            json.dump(all_airports, f, ensure_ascii=False)
                        try:
                            os.replace(tmp_path, OUTPUT_JSON_PATH)
                        except Exception:
                            if os.path.exists(OUTPUT_JSON_PATH):
                                os.remove(OUTPUT_JSON_PATH)
                            os.rename(tmp_path, OUTPUT_JSON_PATH)
                    except Exception as cache_err:
                        print(f"[Loadout Cache Sync] Error saving OUTPUT_JSON_PATH: {cache_err}")
                    AIRPORTS_CACHE = all_airports
                    Api._invalidate_scenery_caches()

                    st['active_loadout_id'] = 'ALL'
                    st['flight_mode'] = {
                        'active': False,
                        'icaos': [],
                        'dep_icao': '',
                        'arr_icao': '',
                        'profile': 'CORRIDOR',
                        'alternates': [],
                        'simbrief_flight': None,
                        'disabled_count': 0,
                        'disabled_folders': [],
                        'disabled_xml_packages': [],
                        'added_xml_packages': [],
                        'disabled_bundle_bgls': []
                    }
                    save_settings(st)
                    return json.dumps({
                        "status": "ok",
                        "active_loadout_id": "ALL",
                        "keep_icaos": [],
                        "active_count": total_custom_airports,
                        "parked_count": 0,
                        "airports": all_airports
                    }, ensure_ascii=False)

                prof = next((p for p in profiles if isinstance(p, dict) and p.get('id') == target_id), None)
                if not prof:
                    return json.dumps({"status": "error", "message": f"Loadout profile '{target_id}' not found."})

                allowed_cats = {str(c).strip().lower() for c in (prof.get('categories') or ['Payware', 'Freeware', 'Asobo'])}
                prefixes_set = {self._normalize_icao_prefix(px) for px in (prof.get('prefixes') or []) if self._normalize_icao_prefix(px)}
                manual_set = {str(ic).strip().upper() for ic in (prof.get('manual_icaos') or []) if str(ic).strip()}

                keep_icaos = set()
                total_custom_airports = 0
                for ap in all_airports:
                    if not isinstance(ap, dict):
                        continue
                    icao = str(ap.get('icao') or '').strip().upper()
                    if not icao:
                        continue

                    sources = ap.get('all_sources') or []
                    custom_sources = [
                        s for s in sources
                        if isinstance(s, dict)
                        and not s.get('is_fix_patch')
                        and not (s.get('is_default') or s.get('pricing_type') == 'Default' or str(s.get('folder_name', '')).startswith('msfs-default-'))
                    ]
                    if custom_sources:
                        total_custom_airports += 1
                        primary_src = next((s for s in custom_sources if not s.get('is_disabled')), custom_sources[0])
                        if primary_src.get('is_payware') or primary_src.get('pricing_type') == 'Payware' or ap.get('is_payware') or ap.get('pricing_type') == 'Payware':
                            norm_cat = 'payware'
                        elif primary_src.get('is_asobo_official') or primary_src.get('pricing_type') == 'Asobo' or ap.get('is_asobo_official') or ap.get('pricing_type') == 'Asobo':
                            norm_cat = 'asobo'
                        else:
                            norm_cat = 'freeware'
                    else:
                        raw_pt = str(ap.get('pricing_type') or 'Default').strip().lower()
                        if raw_pt == 'default' or ap.get('is_default'):
                            if icao in manual_set:
                                keep_icaos.add(icao)
                            continue
                        total_custom_airports += 1
                        if 'payware' in raw_pt or ap.get('is_payware'):
                            norm_cat = 'payware'
                        elif 'asobo' in raw_pt or ap.get('is_asobo_official'):
                            norm_cat = 'asobo'
                        else:
                            norm_cat = 'freeware'

                    if icao in manual_set:
                        keep_icaos.add(icao)
                        continue
                    if norm_cat not in allowed_cats:
                        continue
                    if prefixes_set:
                        ap_country = str(ap.get('country') or ap.get('iso_country') or '').strip().upper()
                        if ap_country not in prefixes_set:
                            continue
                    elif manual_set:
                        # Strictly keep ONLY the pinned airports when no region/country is selected
                        continue
                    keep_icaos.add(icao)

                keep_icaos_list = list(keep_icaos)
                disabled_by_flight_mode = []
                disabled_bundle_bgls = []

                # Single-pass differential folder update in Community (only renames folders whose state actually changes!)
                for cfg in scan_paths_cfg:
                    dp = cfg.get('path', '')
                    if not dp or not os.path.exists(dp):
                        continue
                    is_community = 'community' in dp.lower()
                    if not is_community:
                        continue
                    onestore = os.path.join(dp, 'OneStore')
                    target_dirs = [onestore] if os.path.exists(onestore) else [dp]
                    for td in target_dirs:
                        if not os.path.exists(td):
                            continue
                        try:
                            for item in os.listdir(td):
                                item_p = os.path.join(td, item)
                                if not os.path.isdir(item_p) or item == 'OneStore':
                                    continue
                                item_lower = item.lower()
                                if any(k in item_lower for k in ['asobo-', 'microsoft-', 'official', 'streamed', 'worldupdate', 'cityupdate']):
                                    continue
                                item_clean = item[:-9] if item.endswith('.disabled') else item
                                item_clean_lower = item_clean.lower()
                                item_norm = re.sub(r'^(community|official)?(fs20|fs24)?-?', '', item_clean_lower)

                                if is_core_or_library_package(item_p) or is_core_or_library_package(item_clean):
                                    continue

                                pkg_icaos = folder_to_icaos.get(item_clean_lower) or folder_to_icaos.get(item_norm)
                                if not pkg_icaos:
                                    bundle_icaos = SPECIAL_BUNDLE_MAP.get(item_clean_lower) or SPECIAL_BUNDLE_MAP.get(item_norm)
                                    if not bundle_icaos:
                                        for bk, bv in SPECIAL_BUNDLE_MAP.items():
                                            if bk in item_clean_lower or bk in item_norm:
                                                bundle_icaos = bv
                                                break
                                    if bundle_icaos:
                                        pkg_icaos = set(bundle_icaos)
                                if not pkg_icaos:
                                    pkg_icaos = resolve_package_icaos(item_clean) or resolve_package_icaos(item_norm)

                                is_airport_pkg = (
                                    bool(pkg_icaos)
                                    or (item_clean_lower in third_party_airport_pkgs)
                                    or (item_norm in third_party_airport_pkgs)
                                    or (item_clean_lower in SPECIAL_BUNDLE_MAP)
                                    or (item_norm in SPECIAL_BUNDLE_MAP)
                                    or any(k in item_clean_lower for k in ['francevfr', 'fvfr', '-airport-', '_airport_', '-airfield-', '-aerodrome-'])
                                )
                                if not is_airport_pkg:
                                    continue

                                is_keep = any(k in keep_icaos for k in (pkg_icaos or []))
                                try:
                                    if is_keep:
                                        if item.endswith('.disabled') and item_clean_lower not in all_conflict_sec_lower and item_norm not in all_conflict_sec_lower:
                                            enable_physical_package(item_p)
                                            item_p = os.path.join(td, item_clean)
                                        if pkg_icaos and len(pkg_icaos) > 1 and os.path.exists(item_p):
                                            for b_icao in pkg_icaos:
                                                try:
                                                    if b_icao in keep_icaos:
                                                        set_package_state_for_icao(item_p, b_icao, should_enable=True)
                                                    else:
                                                        set_package_state_for_icao(item_p, b_icao, should_enable=False)
                                                        disabled_bundle_bgls.append([item_p, b_icao])
                                                except Exception:
                                                    pass
                                    else:
                                        if not item.endswith('.disabled'):
                                            dis_p = disable_physical_package(item_p)
                                            if dis_p and dis_p.endswith('.disabled'):
                                                disabled_by_flight_mode.append(item_clean)
                                        else:
                                            disabled_by_flight_mode.append(item_clean)
                                except Exception:
                                    pass
                        except Exception:
                            pass

                disabled_xml_pkgs, added_xml_pkgs = update_msfs_content_xml(
                    keep_icaos=keep_icaos,
                    restore_flight_mode=False,
                    folder_to_icaos=folder_to_icaos,
                    third_party_airport_pkgs=third_party_airport_pkgs,
                    all_airports=all_airports
                )

                # Synchronize is_disabled flags in all_airports and persist to OUTPUT_JSON_PATH (scenery_indexes.json)
                for ap in all_airports:
                    if not isinstance(ap, dict):
                        continue
                    icao = str(ap.get('icao') or '').strip().upper()
                    sources = ap.get('all_sources') or []
                    custom_sources = [
                        s for s in sources
                        if isinstance(s, dict)
                        and not s.get('is_fix_patch')
                        and not (s.get('is_default') or s.get('pricing_type') == 'Default' or str(s.get('folder_name', '')).startswith('msfs-default-'))
                    ]
                    raw_pt = str(ap.get('pricing_type') or 'Default').strip().lower()
                    is_custom_ap = bool(custom_sources) or (raw_pt != 'default' and not ap.get('is_default'))
                    if is_custom_ap:
                        should_disable = (icao not in keep_icaos)
                        ap['is_disabled'] = should_disable
                        for s in custom_sources:
                            fn_clean = str(s.get('folder_name') or '').lower()
                            if fn_clean.endswith('.disabled'):
                                fn_clean = fn_clean[:-9]
                            fn_norm = re.sub(r'^(community|official)?(fs20|fs24)?-?', '', fn_clean)
                            if fn_clean not in all_conflict_sec_lower and fn_norm not in all_conflict_sec_lower:
                                s['is_disabled'] = should_disable

                try:
                    tmp_path = OUTPUT_JSON_PATH + '.tmp'
                    with open(tmp_path, 'w', encoding='utf-8') as f:
                        json.dump(all_airports, f, ensure_ascii=False)
                    try:
                        os.replace(tmp_path, OUTPUT_JSON_PATH)
                    except Exception:
                        if os.path.exists(OUTPUT_JSON_PATH):
                            os.remove(OUTPUT_JSON_PATH)
                        os.rename(tmp_path, OUTPUT_JSON_PATH)
                except Exception as cache_err:
                    print(f"[Loadout Cache Sync] Error saving OUTPUT_JSON_PATH: {cache_err}")
                AIRPORTS_CACHE = all_airports
                Api._invalidate_scenery_caches()

                parked_cnt = max(0, total_custom_airports - len(keep_icaos_list))
                snapshot_data = {
                    "created_at": datetime.now().isoformat(),
                    "route": {
                        "dep_icao": "",
                        "arr_icao": "",
                        "profile": f"LOADOUT:{prof.get('name', target_id)}",
                        "alternates": [],
                        "keep_icaos": keep_icaos_list
                    },
                    "disabled_folders": disabled_by_flight_mode,
                    "disabled_xml_packages": list(disabled_xml_pkgs),
                    "added_xml_packages": list(added_xml_pkgs),
                    "disabled_bundle_bgls": disabled_bundle_bgls,
                    "pre_existing_disabled_folders": pre_existing_disabled,
                    "pre_existing_disabled_xml": pre_existing_disabled_xml
                }
                save_isolation_snapshot(snapshot_data)

                st['active_loadout_id'] = target_id
                st['flight_mode'] = {
                    'active': True,
                    'disabled_count': parked_cnt,
                    'icaos': keep_icaos_list,
                    'dep_icao': '',
                    'arr_icao': '',
                    'profile': f"LOADOUT:{prof.get('name', target_id)}",
                    'base_loadout_id': target_id,
                    'alternates': [],
                    'simbrief_flight': None,
                    'disabled_folders': disabled_by_flight_mode,
                    'disabled_xml_packages': list(disabled_xml_pkgs),
                    'added_xml_packages': list(added_xml_pkgs),
                    'disabled_bundle_bgls': disabled_bundle_bgls
                }
                save_settings(st)

                return json.dumps({
                    "status": "ok",
                    "active_loadout_id": target_id,
                    "profile_name": prof.get('name', target_id),
                    "keep_icaos": keep_icaos_list,
                    "active_count": len(keep_icaos_list),
                    "parked_count": parked_cnt,
                    "airports": all_airports
                }, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def toggle_airport_disabled(self, icao):
        try:
            if self._is_sim_running_guard():
                return json.dumps({
                    "status": "locked_sim_running",
                    "is_sim_running": True,
                    "message": "MSFS RUNNING - SCENERY MODIFICATION LOCKED FOR SAFETY."
                }, ensure_ascii=False)
            icao_target = str(icao).strip().upper()
            if is_core_or_library_package(icao_target):
                return json.dumps({"status": "error", "message": "Protected package cannot be disabled."})
            target_xml_paths = get_existing_content_xml_paths()
            if not target_xml_paths:
                return json.dumps({"status": "error", "message": "Content.xml not found"})

            airports = run_scan()
            ap = next((a for a in airports if a['icao'] == icao_target), None)
            if not ap:
                return json.dumps({"status": "error", "message": f"Airport {icao_target} not found"})

            if ap.get('pricing_type') == 'Asobo':
                return json.dumps({"status": "error", "message": "Asobo base airports cannot be disabled."})

            curr_disabled = ap.get('is_disabled', False)
            should_enable_ap = bool(curr_disabled)

            import xml.etree.ElementTree as ET
            for content_xml_path in target_xml_paths:
                try:
                    is_2020_xml = is_content_xml_2020(content_xml_path)
                    new_active_val = _xml_active_value(should_enable_ap, is_2020=is_2020_xml)
                    tree = ET.parse(content_xml_path)
                    root = tree.getroot()
                    changed = False
                    for p in root.findall('Package'):
                        name = p.get('name', '')
                        clean = name[:-9] if name.endswith('.disabled') else name
                        p_norm = re.sub(r'^(community|official)?(fs20|fs24)?-?', '', clean.lower())

                        for src in ap.get('all_sources', []):
                            fn = src.get('folder_name', '').lower()
                            s_norm = re.sub(r'^(community|official)?(fs20|fs24)?-?', '', fn)
                            if p_norm == s_norm or p_norm in s_norm or s_norm in p_norm:
                                p.set('active', new_active_val)
                                changed = True

                    if changed:
                        tree.write(content_xml_path, encoding='utf-8', xml_declaration=True)
                except Exception as ex:
                    print(f"Error updating {content_xml_path}: {ex}")

            updated_airports = fast_update_airport_cache(icao_target, toggle_all=True)
            return json.dumps({
                "status": "success",
                "icao": icao_target,
                "is_disabled": not curr_disabled,
                "airports": updated_airports
            }, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)})

    def reset_full_database(self):
        try:
            if self._is_sim_running_guard():
                return json.dumps({
                    "status": "locked_sim_running",
                    "is_sim_running": True,
                    "message": "MSFS RUNNING - DATABASE RESET LOCKED FOR SAFETY."
                }, ensure_ascii=False)
            self.restore_all_sceneries(full_reset=True)

            st = get_settings()
            st['flight_mode'] = {'active': False, 'icaos': [], 'disabled_folders': []}
            save_settings(st)

            airports = run_scan()
            global AIRPORTS_CACHE
            AIRPORTS_CACHE = airports
            Api._invalidate_scenery_caches()
            return json.dumps({
                "status": "success",
                "airports": airports
            }, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)})

    def get_settings(self):
        try:
            cfg = dict(get_settings() or {})
            try:
                import leaderboard_sync
                ident = leaderboard_sync.load_local_identity()
                cfg["pilot_callsign"] = str(ident.get("callsign") or "")
            except Exception:
                pass
            try:
                cfg["sim_env"] = get_simulator_environment_summary(cfg)
            except Exception:
                pass
            return json.dumps(cfg, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)})

    def _get_active_isolation_info(self):
        """Inspects settings.json and flight_isolation_snapshot.json to report active/orphaned isolation state."""
        st = get_settings()
        fm = st.get("flight_mode", {})
        if not isinstance(fm, dict):
            fm = {}
        snap = load_isolation_snapshot()
        has_snap = isinstance(snap, dict) and bool(
            snap.get("disabled_folders")
            or snap.get("disabled_xml_packages")
            or snap.get("added_xml_packages")
            or snap.get("disabled_bundle_bgls")
            or snap.get("route_chain_str")
            or snap.get("keep_icaos")
        )
        fm_active = bool(fm.get("active"))
        pending = bool(st.get("pending_auto_restore", False)) or bool(
            isinstance(snap, dict) and snap.get("pending_auto_restore", False)
        )
        disabled_count = int(fm.get("disabled_count") or 0)
        if disabled_count <= 0:
            dis_f = fm.get("disabled_folders") or (snap.get("disabled_folders") if isinstance(snap, dict) else []) or []
            dis_x = fm.get("disabled_xml_packages") or (snap.get("disabled_xml_packages") if isinstance(snap, dict) else []) or []
            disabled_count = len(dis_f) + len(dis_x)
        return {
            "active": fm_active,
            "has_snapshot": has_snap,
            "has_any_isolation": bool(fm_active or has_snap),
            "pending_auto_restore": pending,
            "disabled_count": disabled_count,
        }

    def _set_pending_auto_restore(self, flag: bool):
        """Atomically persists `pending_auto_restore` in settings.json and active snapshot (if present)."""
        try:
            st = get_settings()
            st["pending_auto_restore"] = bool(flag)
            save_settings(st)
        except Exception as e:
            print(f"[AutoRestore] Failed to persist pending_auto_restore in settings: {e}")
        try:
            snap = load_isolation_snapshot()
            if isinstance(snap, dict):
                snap["pending_auto_restore"] = bool(flag)
                save_isolation_snapshot(snap)
        except Exception as e:
            print(f"[AutoRestore] Failed to persist pending_auto_restore in snapshot: {e}")

    def _perform_silent_auto_restore(self, reason="auto", skip_rescan=False):
        """
        Safely restores isolated sceneries on disk without user popups while preserving
        pre_existing_disabled_folders / pre_existing_disabled_xml and conflict secondaries.
        STRICT INVARIANT: Never mutates scenery folders while MSFS is running!
        """
        if self._is_sim_running_guard():
            info = self._get_active_isolation_info()
            if info["has_any_isolation"]:
                self._set_pending_auto_restore(True)
            return {"restored": False, "reason": "sim_running", "re_enabled_count": 0}

        info = self._get_active_isolation_info()
        if not info["has_any_isolation"] and not info["pending_auto_restore"]:
            return {"restored": False, "reason": "none", "re_enabled_count": 0}

        if not info["has_any_isolation"] and info["pending_auto_restore"]:
            self._set_pending_auto_restore(False)
            return {"restored": False, "reason": "cleared_stale_flag", "re_enabled_count": 0}

        print(f"[AutoRestore] Silent scenery restore triggered (reason={reason}, isolated~{info['disabled_count']})...")
        raw_res = self.restore_all_sceneries(full_reset=False, skip_rescan=skip_rescan)
        parsed = {}
        try:
            parsed = json.loads(raw_res) if isinstance(raw_res, str) else (raw_res or {})
        except Exception:
            parsed = {}
        if parsed.get("status") == "ok":
            self._set_pending_auto_restore(False)
            re_cnt = int(parsed.get("re_enabled_count") or 0)
            return {
                "restored": True,
                "reason": reason,
                "re_enabled_count": re_cnt,
                "message": "Previous scenery isolation automatically restored",
            }
        return {
            "restored": False,
            "reason": str(parsed.get("status") or "error"),
            "re_enabled_count": 0,
        }

    def check_startup_orphaned_isolation(self):
        """
        Runs on SceneryX launch:
        - If pending_auto_restore == True OR orphaned isolation snapshot / flight_mode.active exists:
          - MSFS NOT running -> silent automatic restore before map scan + queue subtle startup notice.
          - MSFS IS running  -> keep safety lock active and persist pending_auto_restore=True for post-MSFS restore.
        """
        try:
            info = self._get_active_isolation_info()
            if not info["has_any_isolation"] and not info["pending_auto_restore"]:
                return {"restored": False, "reason": "clean"}
            if self._is_sim_running_guard():
                if info["has_any_isolation"]:
                    self._set_pending_auto_restore(True)
                print("[AutoRestore] Startup detected active/orphaned isolation while MSFS is running — deferred until MSFS closes.")
                return {"restored": False, "reason": "deferred_sim_running"}
            res = self._perform_silent_auto_restore(reason="startup_orphan_recovery", skip_rescan=True)
            if res.get("restored"):
                self._startup_auto_restore_notice = {
                    "restored": True,
                    "re_enabled_count": int(res.get("re_enabled_count") or 0),
                    "message": "Previous scenery isolation automatically restored",
                }
            return res
        except Exception as e:
            print(f"[AutoRestore] Startup check error: {e}")
            return {"restored": False, "reason": "error"}

    def consume_startup_auto_restore_notice(self):
        """Returns and clears the one-shot startup auto-restore notice for the UI."""
        notice = getattr(self, "_startup_auto_restore_notice", None)
        self._startup_auto_restore_notice = None
        return json.dumps(notice or {"restored": False}, ensure_ascii=False)

    def on_msfs_stopped_cleanup(self):
        """
        Triggered by SimulatorLifecycleMonitor after MSFS transitions RUNNING -> STOPPED
        and file-lock settle grace delay has elapsed.
        """
        try:
            # Post-landing Logbook safety net & crash/disconnect rollback (Mini-Batch 17B):
            # Finalizes ONLY if a verified real touchdown + low-speed ground rollout occurred;
            # otherwise rolls back any unfinished mid-flight OOOI cleanly to RESUMABLE.
            try:
                import flight_remote_server
                if hasattr(flight_remote_server, "handle_sim_disconnect_or_crash"):
                    fin = flight_remote_server.handle_sim_disconnect_or_crash()
                else:
                    fin = flight_remote_server.finalize_landed_leg_on_sim_exit()
                if fin.get("finalized") and not getattr(self, "_force_closing", False):
                    m_win_lb = self._get_main_pywebview_window()
                    if m_win_lb is not None:
                        try:
                            m_win_lb.evaluate_js("if (window.refreshLogbookCountBadge) window.refreshLogbookCountBadge(true);")
                        except Exception:
                            pass
            except Exception as lb_err:
                print(f"[Logbook] MSFS stop finalize notice: {lb_err}")

            if self._is_sim_running_guard():
                return
            info = self._get_active_isolation_info()
            close_with_msfs = bool(get_settings().get("close_with_msfs", False))
            should_restore = bool(info["pending_auto_restore"]) or (close_with_msfs and info["has_any_isolation"])
            if not should_restore:
                return
            res = self._perform_silent_auto_restore(
                reason="msfs_stopped",
                skip_rescan=close_with_msfs,
            )
            if res.get("restored") and not close_with_msfs and not getattr(self, "_force_closing", False):
                m_win = self._get_main_pywebview_window()
                if m_win is not None:
                    payload_js = json.dumps({
                        "restored": True,
                        "re_enabled_count": int(res.get("re_enabled_count") or 0),
                        "message": "Previous scenery isolation automatically restored",
                    }, ensure_ascii=False)
                    try:
                        m_win.evaluate_js(
                            f"window.onAutoRestoredIsolationNotice && window.onAutoRestoredIsolationNotice({payload_js})"
                        )
                    except Exception:
                        pass
        except Exception as e:
            print(f"[AutoRestore] Post-MSFS cleanup error: {e}")

    def _shutdown_child_windows_and_services(self):
        """Cleanly tears down child windows, tray icon, and local HTTP remote server."""
        if getattr(self, "_tray_icon", None):
            try:
                self._tray_icon.stop()
            except Exception:
                pass
        for attr in ("_simbrief_child_window", "_simbrief_bg_window"):
            child_w = getattr(self, attr, None)
            setattr(self, attr, None)
            if child_w is not None:
                try:
                    child_w.destroy()
                except Exception:
                    pass
        try:
            import flight_remote_server
            flight_remote_server.stop_remote_server()
        except Exception:
            pass

    def quit_while_sim_running(self):
        """Called by the flat matte 'QUIT ANYWAY' button when MSFS is running."""
        return self.exit_app(restore=False, pending_auto_restore=True)

    def exit_app(self, restore=False, pending_auto_restore=False):
        try:
            sim_running = bool(self._is_sim_running_guard())
            info = self._get_active_isolation_info()
            if sim_running:
                # STRICT SAFETY INVARIANT: Never touch scenery files while MSFS is running!
                if pending_auto_restore or info["has_any_isolation"]:
                    self._set_pending_auto_restore(True)
                try:
                    if flight_perf_tracker.BLACKBOX.is_running:
                        flight_perf_tracker.BLACKBOX.suspend_for_resume()
                except Exception:
                    pass
            else:
                if restore or info["has_any_isolation"] or info["pending_auto_restore"]:
                    self._perform_silent_auto_restore(reason="app_exit", skip_rescan=True)

            self._force_closing = True
            self._shutdown_child_windows_and_services()
            import threading, os
            threading.Timer(0.05, lambda: os._exit(0)).start()
            return json.dumps({"status": "ok"})
        except Exception as e:
            import os
            os._exit(0)
            return json.dumps({"status": "error", "message": str(e)})

    def set_app_language(self, lang):
        try:
            norm = "fr" if str(lang or "").strip().lower().startswith("fr") else "en"
            updated = save_settings({"language": norm}, partial=True)
            try:
                import flight_remote_server
                flight_remote_server.set_remote_panel_language(norm)
            except Exception:
                pass
            if hasattr(self, '_tray_icon') and self._tray_icon:
                try:
                    import pystray
                    show_lbl = 'Afficher SceneryX' if norm == 'fr' else 'Show SceneryX'
                    quit_lbl = 'Quitter' if norm == 'fr' else 'Quit'
                    self._tray_icon.menu = pystray.Menu(
                        pystray.MenuItem(show_lbl, getattr(self, '_on_tray_show', lambda: None), default=True),
                        pystray.MenuItem(quit_lbl, getattr(self, '_on_tray_quit', lambda: None))
                    )
                except Exception:
                    pass
            return json.dumps({"status": "ok", "language": norm, "settings": updated}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)})

    def save_settings(self, settings_json):
        try:
            data = json.loads(settings_json)
            is_partial = False
            if isinstance(data, dict):
                data.pop("sim_env", None)
                is_partial = bool(data.pop("_partial", False))
            paths_touched = isinstance(data, dict) and any(
                k in data for k in ("scan_paths", "community_path", "official_path", "sim_type", "active_sim", "gsx_profile_path")
            )
            if paths_touched:
                data["_last_scan_dir_fingerprint"] = ""
            updated = save_settings(data, partial=is_partial)
            if paths_touched:
                global _CACHED_CONTENT_XML_PATH, _CACHED_CONTENT_XML_SIM
                _CACHED_CONTENT_XML_PATH = None
                _CACHED_CONTENT_XML_SIM = None
                invalidate_content_xml_cache()
                Api._invalidate_scenery_caches()
                Api._invalidate_hangar_caches()
            if isinstance(data, dict) and ("auto_send_crash_reports" in data or "send_anonymous_telemetry" in data):
                try:
                    flight_bug_reporter.add_breadcrumb("SETTINGS", "Updated crash reporting & privacy preferences", {
                        "auto_send_crash_reports": bool(updated.get("auto_send_crash_reports", False)),
                        "send_anonymous_telemetry": bool(updated.get("send_anonymous_telemetry", False)),
                    })
                except Exception:
                    pass
            callsign_sync_res = None
            if isinstance(data, dict) and "pilot_callsign" in data:
                try:
                    import leaderboard_sync
                    cs_res = leaderboard_sync.save_local_callsign(data.get("pilot_callsign"))
                    callsign_sync_res = cs_res
                    if cs_res.get("status") == "ok":
                        leaderboard_sync.sync_leaderboard_profile_async()
                except Exception as cs_err:
                    print(f"[LeaderboardSync] Settings callsign sync warning: {cs_err}")
                    callsign_sync_res = {"status": "error", "error": str(cs_err)}
            exe_xml_sync = None
            if isinstance(data, dict) and "launch_with_msfs" in data:
                try:
                    exe_xml_sync = msfs_lifecycle.sync_msfs_exe_xml(
                        enable=bool(updated.get("launch_with_msfs", False))
                    )
                except Exception as sync_err:
                    print(f"[Lifecycle] exe.xml sync warning: {sync_err}")
                    exe_xml_sync = {"status": "error", "message": str(sync_err)}
            norm = "fr" if str(updated.get("language", "en")).strip().lower().startswith("fr") else "en"
            try:
                import flight_remote_server
                flight_remote_server.set_remote_panel_language(norm)
            except Exception:
                pass
            if hasattr(self, '_tray_icon') and self._tray_icon:
                try:
                    import pystray
                    show_lbl = 'Afficher SceneryX' if norm == 'fr' else 'Show SceneryX'
                    quit_lbl = 'Quitter' if norm == 'fr' else 'Quit'
                    self._tray_icon.menu = pystray.Menu(
                        pystray.MenuItem(show_lbl, getattr(self, '_on_tray_show', lambda: None), default=True),
                        pystray.MenuItem(quit_lbl, getattr(self, '_on_tray_quit', lambda: None))
                    )
                except Exception as ex:
                    print(f"[Tray] Dynamic language update error: {ex}")
            resp = {"status": "ok", "settings": updated}
            if callsign_sync_res is not None:
                resp["callsign_result"] = callsign_sync_res
                if isinstance(callsign_sync_res.get("profile"), dict):
                    resp["leaderboard_profile"] = callsign_sync_res["profile"]
            if exe_xml_sync is not None:
                resp["exe_xml_sync"] = exe_xml_sync
            return json.dumps(resp, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)})

    def get_ratings(self):
        ratings = load_ratings()
        return json.dumps(ratings, ensure_ascii=False)

    def set_rating(self, icao, rating_val):
        try:
            r_float = float(rating_val)
            ratings = save_rating(icao, r_float)
            
            if os.path.exists(OUTPUT_JSON_PATH):
                with open(OUTPUT_JSON_PATH, 'r', encoding='utf-8') as f:
                    airports = json.load(f)
                for ap in airports:
                    if ap['icao'] == icao:
                        ap['rating'] = r_float if r_float > 0 else 0
                compact_p = json.dumps(airports, separators=(',', ':'), ensure_ascii=False)
                with open(OUTPUT_JSON_PATH, 'w', encoding='utf-8') as f:
                    f.write(compact_p)
                if not getattr(sys, 'frozen', False):
                    local_json = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'installed_airports.json')
                    if os.path.exists(local_json) and os.path.abspath(local_json) != os.path.abspath(OUTPUT_JSON_PATH):
                        try:
                            with open(local_json, 'w', encoding='utf-8') as f:
                                f.write(compact_p)
                        except Exception as _sx_err:
                            sx_log.swallowed("main.set_rating", _sx_err)

            Api._invalidate_scenery_caches()
            return json.dumps({"status": "ok", "ratings": ratings})
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)})

    def set_custom_price(self, icao, price_val):
        try:
            p_float = float(price_val) if price_val is not None and str(price_val).strip() != '' else None
            updated_ap, airports, auto_switched = apply_user_scenery_audit_override(
                icao, category=None, price_eur=p_float
            )
            global AIRPORTS_CACHE
            AIRPORTS_CACHE = airports
            Api._invalidate_scenery_caches()
            return json.dumps({
                "status": "ok",
                "updated_airport": updated_ap,
                "auto_switched_payware": bool(auto_switched),
                "airports": airports
            }, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)})

    def toggle_package(self, package_path, icao=None):
        try:
            if is_core_or_library_package(package_path):
                return json.dumps({"status": "error", "message": "Protected aircraft/livery/utility package cannot be modified."})
            target_xml_paths = get_existing_content_xml_paths()
            pkg_name = os.path.basename(package_path)
            clean_pkg = pkg_name[:-9] if pkg_name.endswith('.disabled') else pkg_name
            p_norm = re.sub(r'^(community|official)?(fs20|fs24)?-?', '', clean_pkg.lower())

            target_path = package_path
            if not os.path.exists(target_path):
                settings = get_settings()
                scan_paths_cfg = settings.get("scan_paths", [])
                for cfg in scan_paths_cfg:
                    dp = cfg.get('path', '')
                    if not dp or not os.path.exists(dp):
                        continue
                    dirs = _expand_store_sub_dirs(dp)
                    if dp not in dirs:
                        dirs.append(dp)
                    cand_list = [pkg_name, clean_pkg + '.disabled', clean_pkg] if pkg_name.endswith('.disabled') else [pkg_name, clean_pkg, clean_pkg + '.disabled']
                    found = False
                    for d in dirs:
                        for candidate_name in cand_list:
                            cand = os.path.join(d, candidate_name)
                            if os.path.exists(cand):
                                target_path = cand
                                found = True
                                break
                        if found:
                            break
                    if found:
                        break

            def is_xml_match(clean_target, xml_pkg_name, target_icao=None):
                c1 = clean_target.lower()
                c2 = xml_pkg_name[:-9].lower() if xml_pkg_name.lower().endswith('.disabled') else xml_pkg_name.lower()
                if c1 == c2:
                    return True
                p1 = re.sub(r'^(community|official)?(fs20|fs24)?-?', '', c1)
                p2 = re.sub(r'^(community|official)?(fs20|fs24)?-?', '', c2)
                if p1 == p2:
                    return True
                if target_icao and target_icao.lower() in p1 and target_icao.lower() in p2:
                    if p1 in p2 or p2 in p1:
                        return True
                return False

            # Determine whether we are ENABLING or DISABLING (single clean pass, dialect-aware)
            is_currently_disabled = False

            import xml.etree.ElementTree as ET
            for content_xml_path in target_xml_paths:
                try:
                    is_2020_xml = is_content_xml_2020(content_xml_path)
                    tree = ET.parse(content_xml_path)
                    root = tree.getroot()
                    for p in root.findall('Package'):
                        name = p.get('name', '')
                        if is_xml_match(clean_pkg, name, icao):
                            if _xml_is_disabled(p, is_2020=is_2020_xml) or name.lower().endswith('.disabled'):
                                is_currently_disabled = True
                                break
                except Exception:
                    pass
                if is_currently_disabled:
                    break

            if os.path.exists(target_path):
                if target_path.endswith('.disabled') or os.path.exists(os.path.join(target_path, 'manifest.json.disabled')):
                    is_currently_disabled = True

            should_enable = is_currently_disabled

            # If turning ON target package, find all other packages for this ICAO to disable them (Mutual Exclusion)
            other_packages_to_disable = []
            if should_enable and icao:
                scanned_airports = run_scan()
                ap_obj = next((a for a in scanned_airports if a['icao'].upper() == icao.upper()), None)
                if ap_obj and ap_obj.get('all_sources'):
                    for src in ap_obj['all_sources']:
                        fn = src.get('folder_name', '')
                        fn_clean = fn[:-9] if fn.endswith('.disabled') else fn
                        if fn_clean.lower() != clean_pkg.lower():
                            pkg_p = src.get('package_path', '')
                            other_packages_to_disable.append((fn_clean, pkg_p))

            # 1. Update active simulator's Content.xml for target package AND other conflicting packages for this ICAO
            for content_xml_path in target_xml_paths:
                try:
                    is_2020_xml = is_content_xml_2020(content_xml_path)
                    tree = ET.parse(content_xml_path)
                    root = tree.getroot()
                    changed = False
                    seen_packages = set()
                    to_remove = []

                    for p in list(root.findall('Package')):
                        name = p.get('name', '')
                        clean = name[:-9] if name.lower().endswith('.disabled') else name
                        p.set('name', clean)

                        if clean.lower() in seen_packages:
                            to_remove.append(p)
                            changed = True
                            continue
                        seen_packages.add(clean.lower())
                        
                        if is_xml_match(clean_pkg, name, icao):
                            p.set('active', _xml_active_value(should_enable, is_2020=is_2020_xml))
                            changed = True
                        elif should_enable and icao and icao.lower() in clean.lower():
                            p.set('active', _xml_active_value(False, is_2020=is_2020_xml))
                            changed = True

                    for p in to_remove:
                        root.remove(p)

                    # If target or other packages for this ICAO weren't in Content.xml, add them
                    if clean_pkg.lower() not in seen_packages:
                        new_p = ET.SubElement(root, 'Package')
                        new_p.set('name', clean_pkg)
                        new_p.set('active', _xml_active_value(should_enable, is_2020=is_2020_xml))
                        seen_packages.add(clean_pkg.lower())
                        changed = True

                    for fn_other, p_other in other_packages_to_disable:
                        if fn_other.lower() not in seen_packages:
                            new_p = ET.SubElement(root, 'Package')
                            new_p.set('name', fn_other)
                            new_p.set('active', _xml_active_value(False, is_2020=is_2020_xml))
                            seen_packages.add(fn_other.lower())
                            changed = True

                    if changed:
                        tree.write(content_xml_path, encoding='utf-8', xml_declaration=True)
                except Exception as ex:
                    print(f"Error updating {content_xml_path}: {ex}")

            # 2. Update physical disk files for target package AND other conflicting packages
            if should_enable:
                new_path = enable_physical_package(target_path)
                for fn_other, p_other in other_packages_to_disable:
                    disable_physical_package(p_other)
            else:
                new_path = disable_physical_package(target_path)

            airports = run_scan()
            sync_library_snapshot(airports)
            return json.dumps({"status": "ok", "enabled": should_enable, "new_path": new_path, "airports": airports}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)})

    def disable_single_airport(self, icao):
        try:
            if not icao:
                return json.dumps({"status": "error", "message": "No ICAO provided"})
            if is_core_or_library_package(icao):
                return json.dumps({"status": "error", "message": "Protected package cannot be disabled."})
            
            target_xml_paths = get_existing_content_xml_paths()

            with open(OUTPUT_JSON_PATH, 'r', encoding='utf-8') as f:
                scanned_airports = json.load(f)
            ap_obj = next((a for a in scanned_airports if a['icao'].upper() == icao.upper()), None)

            import xml.etree.ElementTree as ET
            for content_xml_path in target_xml_paths:
                try:
                    is_2020_xml = is_content_xml_2020(content_xml_path)
                    dis_val = _xml_active_value(False, is_2020=is_2020_xml)
                    tree = ET.parse(content_xml_path)
                    root = tree.getroot()
                    changed = False
                    seen_dis = set()
                    for p in root.findall('Package'):
                        name = p.get('name', '')
                        clean = name[:-9] if name.lower().endswith('.disabled') else name
                        p.set('name', clean)
                        seen_dis.add(clean.lower())
                        if icao.lower() in clean.lower():
                            p.set('active', dis_val)
                            changed = True

                    if ap_obj and ap_obj.get('all_sources'):
                        for src in ap_obj['all_sources']:
                            fn = src.get('folder_name', '')
                            fn_clean = fn[:-9] if fn.lower().endswith('.disabled') else fn
                            if fn_clean.lower() not in seen_dis:
                                new_p = ET.SubElement(root, 'Package')
                                new_p.set('name', fn_clean)
                                new_p.set('active', dis_val)
                                seen_dis.add(fn_clean.lower())
                                changed = True

                    if changed:
                        tree.write(content_xml_path, encoding='utf-8', xml_declaration=True)
                except Exception as ex:
                    print(f"Error updating {content_xml_path}: {ex}")

            if ap_obj and ap_obj.get('all_sources'):
                for src in ap_obj['all_sources']:
                    pkg_p = src.get('package_path', '')
                    set_package_state_for_icao(pkg_p, icao, should_enable=False)

            airports = fast_update_airport_cache(icao, toggle_all=True)
            return json.dumps({"status": "ok", "airports": airports}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)})

    def select_scenery_option(self, icao, target_folder_name):
        try:
            if not icao or not target_folder_name:
                return json.dumps({"status": "error", "message": "Missing arguments"})

            target_xml_paths = get_existing_content_xml_paths()

            target_raw_clean = target_folder_name[:-9] if target_folder_name.lower().endswith('.disabled') else target_folder_name
            target_is_path = ('\\' in target_raw_clean or '/' in target_raw_clean)
            target_clean = os.path.basename(target_raw_clean) if target_is_path else target_raw_clean
            target_norm = re.sub(r'^(community|official)?(fs20|fs24)?-?', '', target_clean.lower())

            global AIRPORTS_CACHE
            if AIRPORTS_CACHE is None:
                if os.path.exists(OUTPUT_JSON_PATH):
                    with open(OUTPUT_JSON_PATH, 'r', encoding='utf-8') as f:
                        AIRPORTS_CACHE = json.load(f)
                else:
                    AIRPORTS_CACHE = run_scan()
            scanned_airports = AIRPORTS_CACHE
            ap_obj = next((a for a in scanned_airports if a['icao'].upper() == icao.upper()), None)

            # Build set of package names belonging to THIS specific airport
            airport_pkg_names = set()
            airport_pkg_norms = set()
            if ap_obj and ap_obj.get('all_sources'):
                for src in ap_obj['all_sources']:
                    fn = src.get('folder_name', '')
                    fn_c = fn[:-9] if fn.lower().endswith('.disabled') else fn
                    fn_c_lower = fn_c.lower()
                    airport_pkg_names.add(fn_c_lower)
                    fn_n = re.sub(r'^(community|official)?(fs20|fs24)?-?', '', fn_c_lower)
                    airport_pkg_norms.add(fn_n)

            import xml.etree.ElementTree as ET
            for content_xml_path in target_xml_paths:
                try:
                    tree = ET.parse(content_xml_path)
                    root = tree.getroot()
                    changed = False
                    seen = set()
                    seen_norms = set()
                    to_remove = []

                    for p in list(root.findall('Package')):
                        name = p.get('name', '')
                        clean = name[:-9] if name.lower().endswith('.disabled') else name
                        clean_lower = clean.lower()
                        clean_norm = re.sub(r'^(community|official)?(fs20|fs24)?-?', '', clean_lower)
                        p.set('name', clean)

                        if is_core_or_library_package(clean):
                            continue

                        if clean_lower in seen:
                            to_remove.append(p)
                            changed = True
                            continue
                        seen.add(clean_lower)
                        seen_norms.add(clean_norm)

                        # Only update package if it belongs to this airport
                        is_pkg_for_icao = (clean_lower in airport_pkg_names) or (clean_norm in airport_pkg_norms) or (icao.lower() in clean_lower)

                        if is_pkg_for_icao:
                            is_target = (target_clean != 'DEFAULT') and (
                                clean_lower == target_clean.lower() 
                                or clean_norm == target_norm
                                or ((clean_lower.startswith('fs20-asobo-') or clean_lower.startswith('fs24-asobo-') or clean_lower.startswith('fs20-microsoft-') or clean_lower.startswith('fs24-microsoft-')) and ('asobo' in target_clean.lower() or 'microsoft' in target_clean.lower()))
                            )
                            is_2020_xml = is_content_xml_2020(content_xml_path)
                            p.set('active', _xml_active_value(bool(is_target), is_2020=is_2020_xml))
                            changed = True

                    for p in to_remove:
                        root.remove(p)

                    # Ensure all sources for this airport (including streamed/Asobo) are represented in Content.xml
                    if ap_obj and ap_obj.get('all_sources'):
                        is_2020_xml = is_content_xml_2020(content_xml_path)
                        for src in ap_obj['all_sources']:
                            if src.get('is_fix_patch') or src.get('is_addon'):
                                continue
                            fn = src.get('folder_name', '')
                            fn_clean = fn[:-9] if fn.lower().endswith('.disabled') else fn
                            fn_clean_lower = fn_clean.lower()
                            fn_norm = re.sub(r'^(community|official)?(fs20|fs24)?-?', '', fn_clean_lower)

                            is_target = (target_clean != 'DEFAULT') and (
                                fn_clean_lower == target_clean.lower() 
                                or fn_norm == target_norm
                                or (src.get('is_asobo_official') and ('asobo' in target_clean.lower() or 'microsoft' in target_clean.lower()))
                            )

                            if fn_clean_lower not in seen and fn_norm not in seen_norms:
                                new_p = ET.SubElement(root, 'Package')
                                new_p.set('name', fn_clean)
                                new_p.set('active', _xml_active_value(bool(is_target), is_2020=is_2020_xml))
                                seen.add(fn_clean_lower)
                                seen_norms.add(fn_norm)
                                changed = True

                    if changed:
                        tree.write(content_xml_path, encoding='utf-8', xml_declaration=True)
                except Exception as ex:
                    print(f"Error updating {content_xml_path}: {ex}")

            if ap_obj and ap_obj.get('all_sources'):
                for src in ap_obj['all_sources']:
                    if src.get('is_fix_patch') or src.get('is_addon'):
                        continue
                    fn = src.get('folder_name', '')
                    pkg_p = src.get('package_path', '')
                    clean_pkg_p = pkg_p[:-9] if pkg_p and pkg_p.lower().endswith('.disabled') else pkg_p
                    fn_clean = fn[:-9] if fn.lower().endswith('.disabled') else fn
                    fn_norm = re.sub(r'^(community|official)?(fs20|fs24)?-?', '', fn_clean.lower())

                    if target_clean == 'DEFAULT':
                        is_target = False
                    elif target_is_path and clean_pkg_p:
                        is_target = (os.path.normcase(os.path.abspath(clean_pkg_p)) == os.path.normcase(os.path.abspath(target_raw_clean)))
                    else:
                        is_target = (
                            fn_clean.lower() == target_clean.lower() 
                            or fn_norm == target_norm
                            or (src.get('is_asobo_official') and ('asobo' in target_clean.lower() or 'microsoft' in target_clean.lower()))
                        )
                    if is_target:
                        set_package_state_for_icao(pkg_p, icao, should_enable=True)
                    else:
                        set_package_state_for_icao(pkg_p, icao, should_enable=False)

            try:
                st = get_settings()
                rc_map = st.get("resolved_conflicts", {})
                if not isinstance(rc_map, dict):
                    rc_map = {}
                rc_map[icao.upper()] = {
                    "chosen": target_clean,
                    "chosen_norm": target_norm,
                    "sources": sorted(list(airport_pkg_norms))
                }
                st["resolved_conflicts"] = rc_map
                save_settings(st)
            except Exception as rc_err:
                print(f"[ConflictPersistence] Warning saving resolved conflict for {icao}: {rc_err}")

            airports = fast_update_airport_cache(icao, target_pkg_name=(target_raw_clean if target_clean != 'DEFAULT' else 'DEFAULT'))
            target_ap = next((a for a in airports if a['icao'].upper() == icao.upper()), None)
            return json.dumps({"status": "ok", "updated_airport": target_ap}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)})

    def apply_scenery_config(self, icao, target_folder_name="", fixes_json="{}"):
        try:
            if not icao:
                return json.dumps({"status": "error", "message": "No ICAO provided"})

            fixes_dict = {}
            if fixes_json:
                try:
                    fixes_dict = json.loads(fixes_json)
                except Exception:
                    fixes_dict = {}

            target_xml_paths = get_existing_content_xml_paths()
            target_raw_clean = ""
            target_is_path = False
            target_clean = ""
            target_norm = ""
            if target_folder_name:
                target_raw_clean = target_folder_name[:-9] if target_folder_name.lower().endswith('.disabled') else target_folder_name
                target_is_path = ('\\' in target_raw_clean or '/' in target_raw_clean)
                target_clean = os.path.basename(target_raw_clean) if target_is_path else target_raw_clean
                target_norm = re.sub(r'^(community|official)?(fs20|fs24)?-?', '', target_clean.lower())

            global AIRPORTS_CACHE
            if AIRPORTS_CACHE is None:
                if os.path.exists(OUTPUT_JSON_PATH):
                    with open(OUTPUT_JSON_PATH, 'r', encoding='utf-8') as f:
                        AIRPORTS_CACHE = json.load(f)
                else:
                    AIRPORTS_CACHE = run_scan()
            scanned_airports = AIRPORTS_CACHE
            ap_obj = next((a for a in scanned_airports if a['icao'].upper() == icao.upper()), None)

            # 1. Update Content.xml if needed
            import xml.etree.ElementTree as ET
            for content_xml_path in target_xml_paths:
                try:
                    tree = ET.parse(content_xml_path)
                    root = tree.getroot()
                    changed = False
                    seen = set()
                    seen_norms = set()
                    to_remove = []

                    airport_pkg_names = set()
                    airport_pkg_norms = set()
                    if ap_obj and ap_obj.get('all_sources'):
                        for src in ap_obj['all_sources']:
                            fn = src.get('folder_name', '')
                            fn_c = fn[:-9] if fn.lower().endswith('.disabled') else fn
                            fn_c_lower = fn_c.lower()
                            airport_pkg_names.add(fn_c_lower)
                            fn_n = re.sub(r'^(community|official)?(fs20|fs24)?-?', '', fn_c_lower)
                            airport_pkg_norms.add(fn_n)

                    for p in list(root.findall('Package')):
                        name = p.get('name', '')
                        clean = name[:-9] if name.lower().endswith('.disabled') else name
                        clean_lower = clean.lower()
                        clean_norm = re.sub(r'^(community|official)?(fs20|fs24)?-?', '', clean_lower)
                        p.set('name', clean)

                        if is_core_or_library_package(clean):
                            continue

                        if clean_lower in seen:
                            to_remove.append(p)
                            changed = True
                            continue
                        seen.add(clean_lower)
                        seen_norms.add(clean_norm)

                        # Check if this package is one of the fixes being updated
                        matched_fix = None
                        for fix_name, fix_enabled in fixes_dict.items():
                            c_fix = fix_name[:-9] if fix_name.lower().endswith('.disabled') else fix_name
                            if clean_lower == c_fix.lower() or c_fix.lower() in clean_lower or clean_lower in c_fix.lower():
                                matched_fix = (c_fix, fix_enabled)
                                break

                        if matched_fix is not None:
                            is_2020_xml = is_content_xml_2020(content_xml_path)
                            p.set('active', _xml_active_value(bool(matched_fix[1]), is_2020=is_2020_xml))
                            changed = True
                            continue

                        # If variant is specified, update main scenery packages belonging to this airport
                        if target_clean:
                            is_pkg_for_icao = (clean_lower in airport_pkg_names) or (clean_norm in airport_pkg_norms) or (icao.lower() in clean_lower)
                            if is_pkg_for_icao:
                                is_target = (target_clean != 'DEFAULT') and (
                                    clean_lower == target_clean.lower() 
                                    or clean_norm == target_norm
                                    or ((clean_lower.startswith('fs20-asobo-') or clean_lower.startswith('fs24-asobo-') or clean_lower.startswith('fs20-microsoft-') or clean_lower.startswith('fs24-microsoft-')) and ('asobo' in target_clean.lower() or 'microsoft' in target_clean.lower()))
                                )
                                is_2020_xml = is_content_xml_2020(content_xml_path)
                                p.set('active', _xml_active_value(bool(is_target), is_2020=is_2020_xml))
                                changed = True

                    for p in to_remove:
                        root.remove(p)

                    if target_clean and ap_obj and ap_obj.get('all_sources'):
                        is_2020_xml = is_content_xml_2020(content_xml_path)
                        for src in ap_obj['all_sources']:
                            if src.get('is_fix_patch') or src.get('is_addon'):
                                continue
                            fn = src.get('folder_name', '')
                            fn_clean = fn[:-9] if fn.lower().endswith('.disabled') else fn
                            fn_clean_lower = fn_clean.lower()
                            fn_norm = re.sub(r'^(community|official)?(fs20|fs24)?-?', '', fn_clean_lower)

                            is_target = (target_clean != 'DEFAULT') and (
                                fn_clean_lower == target_clean.lower() 
                                or fn_norm == target_norm
                                or (src.get('is_asobo_official') and ('asobo' in target_clean.lower() or 'microsoft' in target_clean.lower()))
                            )

                            if fn_clean_lower not in seen and fn_norm not in seen_norms:
                                new_p = ET.SubElement(root, 'Package')
                                new_p.set('name', fn_clean)
                                new_p.set('active', _xml_active_value(bool(is_target), is_2020=is_2020_xml))
                                seen.add(fn_clean_lower)
                                seen_norms.add(fn_norm)
                                changed = True

                    if changed:
                        tree.write(content_xml_path, encoding='utf-8', xml_declaration=True)
                except Exception as ex:
                    print(f"Error updating {content_xml_path}: {ex}")

            # 2. Physical package enable/disable for Main Sceneries
            if target_clean and ap_obj and ap_obj.get('all_sources'):
                for src in ap_obj['all_sources']:
                    if src.get('is_fix_patch') or src.get('is_addon'):
                        continue
                    fn = src.get('folder_name', '')
                    pkg_p = src.get('package_path', '')
                    clean_pkg_p = pkg_p[:-9] if pkg_p and pkg_p.lower().endswith('.disabled') else pkg_p
                    fn_clean = fn[:-9] if fn.lower().endswith('.disabled') else fn
                    fn_norm = re.sub(r'^(community|official)?(fs20|fs24)?-?', '', fn_clean.lower())

                    if target_clean == 'DEFAULT':
                        is_target = False
                    elif target_is_path and clean_pkg_p:
                        is_target = (os.path.normcase(os.path.abspath(clean_pkg_p)) == os.path.normcase(os.path.abspath(target_raw_clean)))
                    else:
                        is_target = (
                            fn_clean.lower() == target_clean.lower() 
                            or fn_norm == target_norm
                            or (src.get('is_asobo_official') and ('asobo' in target_clean.lower() or 'microsoft' in target_clean.lower()))
                        )
                    if is_target:
                        set_package_state_for_icao(pkg_p, icao, should_enable=True)
                    else:
                        set_package_state_for_icao(pkg_p, icao, should_enable=False)

            # 3. Physical package enable/disable for Fixes & Overlays
            if fixes_dict and ap_obj and ap_obj.get('all_sources'):
                for fix_name, fix_enabled in fixes_dict.items():
                    c_fix = fix_name[:-9] if fix_name.lower().endswith('.disabled') else fix_name
                    for src in ap_obj['all_sources']:
                        fn = src.get('folder_name', '')
                        fn_clean = fn[:-9] if fn.lower().endswith('.disabled') else fn
                        if fn_clean.lower() == c_fix.lower() or c_fix.lower() in fn_clean.lower() or fn_clean.lower() in c_fix.lower():
                            pkg_p = src.get('package_path', '')
                            if fix_enabled:
                                enable_physical_package(pkg_p)
                            else:
                                disable_physical_package(pkg_p)
                            break

            # 3b. Persist resolved conflict choice in settings.json
            if target_clean:
                try:
                    st = get_settings()
                    rc_map = st.get("resolved_conflicts", {})
                    if not isinstance(rc_map, dict):
                        rc_map = {}
                    rc_map[icao.upper()] = {
                        "chosen": target_clean,
                        "chosen_norm": target_norm,
                        "sources": sorted(list(airport_pkg_norms))
                    }
                    st["resolved_conflicts"] = rc_map
                    save_settings(st)
                except Exception as rc_err:
                    print(f"[ConflictPersistence] Warning saving resolved conflict in apply_scenery_config for {icao}: {rc_err}")

            # 4. Update cache
            airports = fast_update_airport_cache(icao, target_pkg_name=(target_raw_clean if target_clean else None))
            target_ap = next((a for a in airports if a['icao'].upper() == icao.upper()), None)

            # 5. Synchronize fix states in target_ap
            if target_ap and fixes_dict:
                for fix_name, fix_enabled in fixes_dict.items():
                    c_fix = fix_name[:-9] if fix_name.lower().endswith('.disabled') else fix_name
                    for s in target_ap.get('all_sources', []):
                        fn = s.get('folder_name', '')
                        fn_clean = fn[:-9] if fn.lower().endswith('.disabled') else fn
                        if fn_clean.lower() == c_fix.lower() or c_fix.lower() in fn_clean.lower() or fn_clean.lower() in c_fix.lower():
                            s['is_disabled'] = not fix_enabled
                            s['folder_name'] = fn_clean if fix_enabled else (fn_clean + '.disabled')
                            p = s.get('package_path', '')
                            clean_p = p[:-9] if p and p.endswith('.disabled') else p
                            if clean_p:
                                s['package_path'] = clean_p if fix_enabled else (clean_p + '.disabled')

            if os.path.exists(OUTPUT_JSON_PATH):
                try:
                    compact_p = json.dumps(airports, separators=(',', ':'), ensure_ascii=False)
                    with open(OUTPUT_JSON_PATH, 'w', encoding='utf-8') as f:
                        f.write(compact_p)
                    if not getattr(sys, 'frozen', False):
                        local_json = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'installed_airports.json')
                        if os.path.exists(local_json) and os.path.abspath(local_json) != os.path.abspath(OUTPUT_JSON_PATH):
                            try:
                                with open(local_json, 'w', encoding='utf-8') as f:
                                    f.write(compact_p)
                            except Exception as _sx_err:
                                sx_log.swallowed("main.apply_scenery_config", _sx_err)
                except Exception as _sx_err:
                    sx_log.swallowed("main.apply_scenery_config", _sx_err)

            Api._invalidate_scenery_caches()
            return json.dumps({"status": "ok", "updated_airport": target_ap}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)})

    def toggle_fix_patch(self, path, icao):
        try:
            if not path:
                return json.dumps({"status": "error", "message": "No path provided"})
            if is_core_or_library_package(path):
                return json.dumps({"status": "error", "message": "Protected package cannot be modified."})

            target_xml_paths = get_existing_content_xml_paths()
            
            clean_name = os.path.basename(path)
            if clean_name.lower().endswith('.disabled'):
                clean_name = clean_name[:-9]

            target_path = path
            if not os.path.isabs(target_path) or not os.path.exists(target_path):
                if os.path.exists(OUTPUT_JSON_PATH):
                    with open(OUTPUT_JSON_PATH, 'r', encoding='utf-8') as f:
                        scanned_airports = json.load(f)
                else:
                    scanned_airports = run_scan()
                found_path = None
                for ap in scanned_airports:
                    for src in ap.get('all_sources', []):
                        fn = src.get('folder_name', '')
                        pkg_p = src.get('package_path', '')
                        if fn.lower() == clean_name.lower() or fn.lower() == (clean_name + '.disabled').lower():
                            if pkg_p and os.path.exists(pkg_p):
                                found_path = pkg_p
                                break
                    if found_path:
                        break
                if found_path:
                    target_path = found_path

            is_currently_disabled = target_path.endswith('.disabled') or os.path.exists(os.path.join(target_path, 'manifest.json.disabled')) or os.path.exists(target_path + '.disabled')
            should_enable = is_currently_disabled

            import xml.etree.ElementTree as ET
            for content_xml_path in target_xml_paths:
                try:
                    is_2020_xml = is_content_xml_2020(content_xml_path)
                    tree = ET.parse(content_xml_path)
                    root = tree.getroot()
                    changed = False
                    for p in root.findall('Package'):
                        name = p.get('name', '')
                        clean = name[:-9] if name.lower().endswith('.disabled') else name
                        p.set('name', clean)
                        if clean.lower() == clean_name.lower() or clean_name.lower() in clean.lower() or clean.lower() in clean_name.lower():
                            p.set('active', _xml_active_value(bool(should_enable), is_2020=is_2020_xml))
                            changed = True
                    if changed:
                        tree.write(content_xml_path, encoding='utf-8', xml_declaration=True)
                except Exception as ex:
                    print(f"Error updating {content_xml_path}: {ex}")

            if should_enable:
                enable_physical_package(target_path)
            else:
                disable_physical_package(target_path)

            airports = fast_update_airport_cache(icao, fix_path_toggled=clean_name, fix_enabled=should_enable) if icao else run_scan()
            target_ap = next((a for a in airports if a['icao'].upper() == (icao or '').upper()), None) if icao else None
            return json.dumps({"status": "ok", "enabled": should_enable, "updated_airport": target_ap}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)})

    def optimize_flight(self, keep_icaos_json):
        if IS_LITE:
            return json.dumps({"status": "locked", "is_lite": True, "message": "Flight Plan Optimizer is only available in SceneryX Pro."})
        return self.optimize_flight_mode(keep_icaos_json)

    def optimize_flight_mode(self, keep_icaos_json):
        if IS_LITE:
            return json.dumps({"status": "locked", "is_lite": True, "message": "Flight Plan Optimizer is only available in SceneryX Pro."})
        try:
            if self._is_sim_running_guard():
                return json.dumps({
                    "status": "locked_sim_running",
                    "is_sim_running": True,
                    "message": "MSFS RUNNING - SCENERY OPTIMIZATION LOCKED FOR SAFETY."
                }, ensure_ascii=False)
            with self._scenery_mutation_lock:
                if self._is_sim_running_guard():
                    return json.dumps({
                        "status": "locked_sim_running",
                        "is_sim_running": True,
                        "message": "MSFS RUNNING - SCENERY OPTIMIZATION LOCKED FOR SAFETY."
                    }, ensure_ascii=False)

                raw_param = json.loads(keep_icaos_json)
                dep_icao = ''
                arr_icao = ''
                profile = 'CORRIDOR'
                alternates = []
                simbrief_flight = None
                base_loadout_id = None
                rotation_icaos = []
                route_chain_str = ''
                kept_scenery_count = 0
                isolated_scenery_count = None
                scope_mode = 'DIRECT'
                include_alternates = True
                ram_saved_gb = ''
                vram_saved_mb = 0
                dispatch_rotation = None

                if isinstance(raw_param, dict):
                    keep_icaos = {str(ic).strip().upper() for ic in (raw_param.get('keep_icaos') or []) if ic}
                    dep_icao = str(raw_param.get('dep_icao') or '').strip().upper()
                    arr_icao = str(raw_param.get('arr_icao') or '').strip().upper()
                    profile = raw_param.get('profile', 'DIRECT')
                    scope_mode = str(raw_param.get('scope_mode') or ('CORRIDOR' if profile in ('CORRIDOR', 'SIMBRIEF') else 'DIRECT')).strip().upper()
                    if 'include_alternates' in raw_param:
                        include_alternates = bool(raw_param.get('include_alternates'))
                    alternates = raw_param.get('alternates', [])
                    simbrief_flight = raw_param.get('simbrief_flight', None)
                    base_loadout_id = raw_param.get('base_loadout_id', None)
                    rotation_icaos = [str(ic).strip().upper() for ic in (raw_param.get('rotation_icaos') or []) if ic]
                    route_chain_str = str(raw_param.get('route_chain_str') or '').strip()
                    try:
                        kept_scenery_count = int(raw_param.get('kept_scenery_count') or 0)
                    except Exception:
                        kept_scenery_count = 0
                    if raw_param.get('isolated_scenery_count') is not None:
                        try:
                            isolated_scenery_count = max(0, int(raw_param.get('isolated_scenery_count')))
                        except Exception:
                            isolated_scenery_count = None
                    ram_saved_gb = str(raw_param.get('ram_saved_gb') or '').strip()
                    try:
                        vram_saved_mb = int(raw_param.get('vram_saved_mb') or 0)
                    except Exception:
                        vram_saved_mb = 0
                    if isinstance(raw_param.get('dispatch_rotation'), dict):
                        dispatch_rotation = raw_param.get('dispatch_rotation')
                else:
                    keep_icaos = {str(ic).strip().upper() for ic in (raw_param or []) if ic}

                settings = get_settings()
                if load_isolation_snapshot() or settings.get('flight_mode', {}).get('active'):
                    self.restore_all_sceneries(full_reset=False)
                    settings = get_settings()
                scan_paths_cfg = settings.get("scan_paths", [])

                all_airports = run_scan()
                folder_to_icaos, third_party_airport_pkgs = get_folder_to_icaos_map(all_airports)

                # Record all pre-existing disabled packages across all scan folders and Content.xml to guarantee lossless rollback
                pre_existing_disabled = []
                for cfg in scan_paths_cfg:
                    dp = cfg.get('path', '')
                    if not os.path.exists(dp):
                        continue
                    target_dirs = _expand_store_sub_dirs(dp)
                    for td in target_dirs:
                        if not os.path.exists(td):
                            continue
                        try:
                            for item in os.listdir(td):
                                if item.endswith('.disabled'):
                                    pre_existing_disabled.append(item)
                        except Exception:
                            pass

                pre_existing_disabled_xml = []
                for xml_path in get_content_xml_paths():
                    if os.path.exists(xml_path):
                        try:
                            import xml.etree.ElementTree as ET
                            is_2020_xml = is_content_xml_2020(xml_path)
                            tree = ET.parse(xml_path)
                            for elem in tree.getroot().findall('Package'):
                                if _xml_is_disabled(elem, is_2020=is_2020_xml):
                                    pre_existing_disabled_xml.append(elem.get('name', ''))
                        except Exception:
                            pass

                enabled_count = 0
                disabled_count = 0
                disabled_by_flight_mode = []
                disabled_bundle_bgls = []

                for cfg in scan_paths_cfg:
                    dp = cfg.get('path', '')
                    if not os.path.exists(dp):
                        continue

                    dp_lower = dp.lower()
                    is_community = 'community' in dp_lower

                    target_dirs = _expand_store_sub_dirs(dp)

                    for td in target_dirs:
                        if not os.path.exists(td):
                            continue
                        try:
                            for item in os.listdir(td):
                                item_p = os.path.join(td, item)
                                if not os.path.isdir(item_p) or item.lower() in ('onestore', 'steam'):
                                    continue

                                item_lower = item.lower()
                                # Never rename official Asobo/Microsoft packages physically
                                if any(k in item_lower for k in ['asobo-', 'microsoft-', 'official', 'streamed', 'worldupdate', 'cityupdate']):
                                    continue

                                item_clean = item[:-9] if item.endswith('.disabled') else item
                                item_clean_lower = item_clean.lower()
                                item_norm = re.sub(r'^(community|official)?(fs20|fs24)?-?', '', item_clean_lower)

                                # STRICT IMMUNITY GUARD: Never touch aircraft, liveries, tools or core utilities
                                if is_core_or_library_package(item_p) or is_core_or_library_package(item_clean):
                                    continue

                                pkg_icaos = folder_to_icaos.get(item_clean_lower) or folder_to_icaos.get(item_norm)
                                if not pkg_icaos:
                                    bundle_icaos = SPECIAL_BUNDLE_MAP.get(item_clean_lower) or SPECIAL_BUNDLE_MAP.get(item_norm)
                                    if not bundle_icaos:
                                        for bk, bv in SPECIAL_BUNDLE_MAP.items():
                                            if bk in item_clean_lower or bk in item_norm:
                                                bundle_icaos = bv
                                                break
                                    if bundle_icaos:
                                        pkg_icaos = set(bundle_icaos)

                                if not pkg_icaos:
                                    pkg_icaos = resolve_package_icaos(item_clean) or resolve_package_icaos(item_norm)

                                # Known Handcrafted / Payware Airport name patterns (Gatwick, Frankfurt, Vancouver, etc.)
                                if not pkg_icaos:
                                    for t_icao, t_words in [
                                        ('EGKK', ['gatwick', 'egkk']),
                                        ('EDDF', ['frankfurt', 'eddf']),
                                        ('CYVR', ['vancouver', 'cyvr']),
                                        ('LFBD', ['bordeaux', 'merignac', 'lfbd']),
                                        ('LFML', ['marseille', 'lfml']),
                                        ('LFKB', ['bastia', 'lfkb'])
                                    ]:
                                        if any(w in item_clean_lower for w in t_words):
                                            pkg_icaos = {t_icao}
                                            break

                                # ONLY process packages that actually represent airport sceneries!
                                # NEVER rename liveries, aircraft, tools, GSX, or utilities!
                                is_airport_pkg = (
                                    bool(pkg_icaos)
                                    or (item_clean_lower in third_party_airport_pkgs)
                                    or (item_norm in third_party_airport_pkgs)
                                    or (item_clean_lower in SPECIAL_BUNDLE_MAP)
                                    or (item_norm in SPECIAL_BUNDLE_MAP)
                                    or any(k in item_clean_lower for k in ['francevfr', 'fvfr', '-airport-', '_airport_', '-airfield-', '-aerodrome-'])
                                )
                                if not is_airport_pkg:
                                    continue

                                is_keep = any(k in keep_icaos for k in (pkg_icaos or []))

                                if is_community:
                                    try:
                                        # Never re-enable packages that were already disabled prior to flight mode
                                        if not is_keep and not item.endswith('.disabled'):
                                            dis_p = disable_physical_package(item_p)
                                            if dis_p and dis_p.endswith('.disabled'):
                                                disabled_count += 1
                                                disabled_by_flight_mode.append(item)
                                        elif not is_keep and item.endswith('.disabled'):
                                            disable_physical_package(item_p)
                                        elif is_keep and pkg_icaos and len(pkg_icaos) > 1 and not item.endswith('.disabled'):
                                            # Multi-airport bundle (e.g. France VFR sevfrairports)
                                            # Dissociate non-kept ICAOs inside this bundle by disabling their specific BGLs!
                                            for b_icao in pkg_icaos:
                                                if b_icao not in keep_icaos:
                                                    try:
                                                        set_package_state_for_icao(item_p, b_icao, should_enable=False)
                                                        disabled_bundle_bgls.append((item_p, b_icao))
                                                        disabled_count += 1
                                                    except Exception as bgl_err:
                                                        print(f"Error dissociating bundle airport {b_icao} in {item}: {bgl_err}")
                                    except Exception as rename_err:
                                        print(f"Skipping package state change for {item}: {rename_err}")
                        except Exception as e:
                            print(f"Error processing {td} during flight optimizer:", e)

                # Update MSFS Native Content.xml (UserDisabled / Activated)
                disabled_xml_pkgs, added_xml_pkgs = update_msfs_content_xml(
                    keep_icaos=keep_icaos,
                    restore_flight_mode=False,
                    folder_to_icaos=folder_to_icaos,
                    third_party_airport_pkgs=third_party_airport_pkgs,
                    all_airports=all_airports
                )

                # Sanitize MSFS Content.xml unconditionally (forces all aircraft, liveries and utilities to Activated)
                sanitize_msfs_content_xml()

                # Merge with existing state if flight mode was already partially active
                existing_flight_cfg = settings.get('flight_mode', {})
                existing_folders = set(existing_flight_cfg.get('disabled_folders', []))
                existing_xml = set(existing_flight_cfg.get('disabled_xml_packages', []))
                existing_added = set(existing_flight_cfg.get('added_xml_packages', []))
                existing_bundle_bgls = existing_flight_cfg.get('disabled_bundle_bgls', [])

                all_disabled_folders = list(existing_folders.union(disabled_by_flight_mode))
                all_disabled_xml = list(existing_xml.union(disabled_xml_pkgs))
                all_added_xml = list(existing_added.union(added_xml_pkgs))
                all_bundle_bgls = existing_bundle_bgls + [list(pair) for pair in disabled_bundle_bgls if list(pair) not in existing_bundle_bgls]

                # Compute exact unique isolated airport count (avoiding double-counting Community folders + Content.xml entries)
                unique_disabled_pkg_names = {
                    (f[:-9] if str(f).lower().endswith('.disabled') else str(f)).lower()
                    for f in all_disabled_folders
                }.union({
                    re.sub(r'^(community|official)?(fs20|fs24)?-?', '', str(x).lower())
                    for x in all_disabled_xml
                })
                raw_pkg_disabled_count = len(unique_disabled_pkg_names) + len(all_bundle_bgls)
                total_disabled_count = isolated_scenery_count if isolated_scenery_count is not None else raw_pkg_disabled_count

                # Persist atomic isolation snapshot to disk
                snapshot_data = {
                    "created_at": datetime.now().isoformat(),
                    "route": {
                        "dep_icao": dep_icao,
                        "arr_icao": arr_icao,
                        "rotation_icaos": rotation_icaos,
                        "route_chain_str": route_chain_str,
                        "profile": profile,
                        "alternates": alternates,
                        "keep_icaos": list(keep_icaos)
                    },
                    "disabled_folders": all_disabled_folders,
                    "disabled_xml_packages": all_disabled_xml,
                    "added_xml_packages": all_added_xml,
                    "disabled_bundle_bgls": all_bundle_bgls,
                    "pre_existing_disabled_folders": pre_existing_disabled,
                    "pre_existing_disabled_xml": pre_existing_disabled_xml
                }
                save_isolation_snapshot(snapshot_data)

                if base_loadout_id and base_loadout_id != 'NONE_ROUTE_ONLY':
                    settings['active_loadout_id'] = base_loadout_id
                elif base_loadout_id == 'NONE_ROUTE_ONLY':
                    settings['active_loadout_id'] = 'ALL'

                settings['flight_mode'] = {
                    'active': True,
                    'disabled_count': total_disabled_count,
                    'kept_scenery_count': kept_scenery_count,
                    'scope_mode': scope_mode,
                    'include_alternates': include_alternates,
                    'ram_saved_gb': ram_saved_gb,
                    'vram_saved_mb': vram_saved_mb,
                    'icaos': list(keep_icaos),
                    'dep_icao': dep_icao,
                    'arr_icao': arr_icao,
                    'rotation_icaos': rotation_icaos,
                    'route_chain_str': route_chain_str,
                    'dispatch_rotation': dispatch_rotation,
                    'profile': profile,
                    'base_loadout_id': base_loadout_id or settings.get('active_loadout_id') or 'ALL',
                    'alternates': alternates,
                    'simbrief_flight': simbrief_flight,
                    'disabled_folders': all_disabled_folders,
                    'disabled_xml_packages': all_disabled_xml,
                    'added_xml_packages': all_added_xml,
                    'disabled_bundle_bgls': all_bundle_bgls
                }
                save_settings(settings)

                try:
                    raw_visit_list = rotation_icaos if rotation_icaos else [dep_icao, arr_icao]
                    visit_targets = [ic for ic in raw_visit_list if ic and len(str(ic).strip()) in (3, 4)]
                    if visit_targets:
                        dispatch_engine.record_airport_visit(
                            visit_targets,
                            source="smart_dispatch" if dispatch_rotation else "route_optimizer"
                        )
                except Exception as _ve:
                    print(f"[DispatchEngine] Visit record notice: {_ve}")

                airports = run_scan()
                global AIRPORTS_CACHE
                AIRPORTS_CACHE = airports
                Api._invalidate_scenery_caches()
                Api._AIRPORTS_JSON_CACHE = json.dumps(airports, separators=(',', ':'), ensure_ascii=False)
                return json.dumps({
                    "status": "ok",
                    "enabled_count": enabled_count,
                    "disabled_count": total_disabled_count,
                    "kept_icaos": sorted(keep_icaos),
                    "airports": airports
                }, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)})

    def get_route_isolation_audit(self, params_json="{}"):
        """
        Read-only Package Isolation Audit & Transparency Engine.
        Classifies all scanned Community packages and custom Marketplace/Official airport sceneries into 5 transparent buckets:
          1. disabled_off_route     — Eligible & Disabled (Off-route airport)
          2. kept_active_route      — Kept Enabled (Active route / corridor / base loadout)
          3. kept_shared_library    — Kept Enabled (Shared library / dependency)
          4. excluded_outside_scope — Excluded (Outside scope: aircraft / global tool)
          5. unknown_manual_review  — Unknown / Manual review (unclassified folder left untouched)
        Works both as a live preview before clicking Apply and as a post-Apply verification audit.
        """
        try:
            req = {}
            if params_json:
                req = json.loads(params_json) if isinstance(params_json, str) else dict(params_json)

            settings = get_settings()
            fm_cfg = settings.get("flight_mode", {}) if isinstance(settings.get("flight_mode"), dict) else {}
            fm_active = bool(fm_cfg.get("active", False))

            all_airports = AIRPORTS_CACHE if (isinstance(AIRPORTS_CACHE, list) and AIRPORTS_CACHE) else None
            if not all_airports:
                if os.path.exists(OUTPUT_JSON_PATH):
                    try:
                        with open(OUTPUT_JSON_PATH, "r", encoding="utf-8") as f:
                            all_airports = json.load(f)
                    except Exception:
                        all_airports = []
                if not all_airports:
                    all_airports = run_scan()

            ap_by_icao = {}
            all_custom_icaos = set()
            for ap in (all_airports or []):
                if not isinstance(ap, dict):
                    continue
                ic = str(ap.get("icao") or "").strip().upper()
                if not ic:
                    continue
                ap_by_icao[ic] = ap
                if not ap.get("is_default") and str(ap.get("pricing_type") or "").lower() != "default":
                    all_custom_icaos.add(ic)

            has_explicit_keep = isinstance(req, dict) and ("keep_icaos" in req) and (req.get("keep_icaos") is not None)
            if has_explicit_keep:
                keep_icaos = {str(x).strip().upper() for x in (req.get("keep_icaos") or []) if str(x).strip()}
                dep_icao = str(req.get("dep_icao") or "").strip().upper()
                arr_icao = str(req.get("arr_icao") or "").strip().upper()
                profile = str(req.get("profile") or "CORRIDOR").strip().upper()
                is_preview = bool(req.get("is_preview", not fm_active))
            elif fm_active:
                keep_icaos = {str(x).strip().upper() for x in (fm_cfg.get("icaos") or []) if str(x).strip()}
                dep_icao = str(fm_cfg.get("dep_icao") or "").strip().upper()
                arr_icao = str(fm_cfg.get("arr_icao") or "").strip().upper()
                profile = str(fm_cfg.get("profile") or "CORRIDOR").strip().upper()
                is_preview = False
            else:
                keep_icaos = set(all_custom_icaos)
                dep_icao = ""
                arr_icao = ""
                profile = "ALL ACTIVE"
                is_preview = True

            route_icaos = {str(x).strip().upper() for x in (req.get("route_icaos") or []) if str(x).strip()}
            if dep_icao:
                route_icaos.add(dep_icao)
            if arr_icao:
                route_icaos.add(arr_icao)
            for alt_item in (req.get("alternates") or fm_cfg.get("alternates") or []):
                alt_ic = alt_item if isinstance(alt_item, str) else (alt_item.get("icao") if isinstance(alt_item, dict) else "")
                if alt_ic:
                    route_icaos.add(str(alt_ic).strip().upper())

            route_lbl = f"{dep_icao} ➔ {arr_icao} ({profile})" if (dep_icao and arr_icao) else (profile or "Active Ruleset")

            snapshot = load_isolation_snapshot() or {}
            pre_dis_set = {
                (f[:-9] if str(f).lower().endswith(".disabled") else str(f)).lower()
                for f in (snapshot.get("pre_existing_disabled_folders") or fm_cfg.get("pre_existing_disabled_folders") or [])
                if f
            }

            folder_to_icaos, third_party_airport_pkgs = get_folder_to_icaos_map(all_airports)
            scan_paths_cfg = settings.get("scan_paths", [])

            shared_lib_keywords = (
                "modellib", "model-lib", "model_lib", "commonlibrary", "object-library", "asset-library",
                "assetpack", "asset-pack", "library", "-libs", "_libs", "windy-things", "dave-3d",
                "totof", "emerald", "uk2000-common", "orbx-libs", "aerosoft-vdgs", "noolaero",
                "gsx-world-of-jetways", "we-love-vfr", "welovevfr", "mamudesign", "puffinflight",
                "gaist", "seafront", "vessels", "ships", "bijan", "rex-accu", "zinertek",
                "terrain-mesh", "elevation-mesh", "lidar", "coastline", "waterfix", "water-fix",
                "nightlighting", "night-lighting", "3d-night", "landmarks", "landmark", "citypack",
                "city-pack", "citytimes", "moderncities", "vfr-landmarks", "obstacles", "powerlines",
                "windfarms", "solarfarms", "material-lib", "materiallibs"
            )
            aircraft_livery_keywords = (
                "aircraft", "livery", "liveries", "fnx-", "fenix", "pmdg", "flybywire", "fbw-",
                "fslabs", "inibuilds-aircraft", "aerosoft-aircraft", "justflight-aircraft",
                "tfdi", "maddog", "headwind", "salty", "horizon", "blackbird", "milviz", "got-friends",
                "hpg-", "cowan", "a319", "a320", "a321", "a330", "a350", "a380", "b737", "b747", "b777", "b787", "crj"
            )

            audit_items = []
            seen_pkg_keys = set()

            for cfg in scan_paths_cfg:
                dp = cfg.get("path", "")
                if not dp or not os.path.exists(dp):
                    continue
                is_community = "community" in dp.lower()
                if not is_community:
                    continue
                target_dirs = _expand_store_sub_dirs(dp)

                for td in target_dirs:
                    if not os.path.exists(td):
                        continue
                    try:
                        entries = sorted(os.listdir(td), key=lambda s: s.lower())
                    except Exception:
                        continue

                    for item in entries:
                        item_p = os.path.join(td, item)
                        if not os.path.isdir(item_p) or item.lower() in ("onestore", "steam"):
                            continue
                        is_disk_disabled = item.lower().endswith(".disabled")
                        item_clean = item[:-9] if is_disk_disabled else item
                        item_clean_lower = item_clean.lower()
                        item_norm = re.sub(r"^(community|official)?(fs20|fs24)?-?", "", item_clean_lower)
                        if item_clean_lower in seen_pkg_keys:
                            continue
                        seen_pkg_keys.add(item_clean_lower)

                        # Read lightweight manifest metadata if present
                        mdata = {}
                        for m_cand in ("manifest.json", "manifest.json.disabled"):
                            mp = os.path.join(item_p, m_cand)
                            if os.path.isfile(mp):
                                try:
                                    with open(mp, "r", encoding="utf-8", errors="ignore") as mf:
                                        mdata = json.load(mf) or {}
                                except Exception:
                                    mdata = {}
                                break
                        ctype = str(mdata.get("content_type") or "").strip().upper()
                        m_creator = str(mdata.get("creator") or mdata.get("manufacturer") or mdata.get("author") or "").strip()

                        # 1. Official Asobo/Microsoft core packages placed inside Community
                        if any(k in item_clean_lower for k in ("asobo-", "microsoft-", "fs-base")):
                            audit_items.append({
                                "package": item_clean,
                                "category": "excluded_outside_scope",
                                "icaos": [],
                                "vendor": "Microsoft / Asobo",
                                "scenery_type": "Core",
                                "disk_state": "Immune",
                                "reason": "Official Microsoft / Asobo package — immune from physical folder renaming."
                            })
                            continue

                        # 2. Protected system / aircraft / livery / global tool / shared library check
                        is_protected = is_core_or_library_package(item_p) or is_core_or_library_package(item_clean)
                        if is_protected:
                            has_airplanes_dir = (
                                os.path.isdir(os.path.join(item_p, "SimObjects", "Airplanes"))
                                or os.path.isdir(os.path.join(item_p, "SimObjects", "Rotorcraft"))
                            )
                            is_shared_lib = (
                                (ctype == "SCENERY" and not has_airplanes_dir and not any(k in item_clean_lower for k in aircraft_livery_keywords))
                                and (
                                    any(k in item_clean_lower or k in item_norm for k in shared_lib_keywords)
                                    or os.path.isdir(os.path.join(item_p, "MaterialLibs"))
                                    or os.path.isdir(os.path.join(item_p, "ModelLib"))
                                    or os.path.isdir(os.path.join(item_p, "scenery"))
                                    or os.path.isdir(os.path.join(item_p, "Scenery"))
                                )
                            ) or any(k in item_clean_lower or k in item_norm for k in shared_lib_keywords)

                            if is_shared_lib and ctype not in ("AIRCRAFT", "LIVERY", "INSTRUMENT", "AVIONICS"):
                                audit_items.append({
                                    "package": item_clean,
                                    "category": "kept_shared_library",
                                    "icaos": [],
                                    "vendor": m_creator or "Shared Library",
                                    "scenery_type": "Library",
                                    "disk_state": "Parked (Manual)" if is_disk_disabled else "Active (Protected)",
                                    "reason": "Shared 3D model, VDGS, or environment library — kept enabled so airport sceneries never miss dependencies."
                                })
                            else:
                                is_acft = ctype in ("AIRCRAFT", "LIVERY") or has_airplanes_dir or any(k in item_clean_lower for k in aircraft_livery_keywords)
                                scope_lbl = "Aircraft / Livery add-on" if is_acft else f"Global utility / tool ({ctype or 'TOOL'})"
                                audit_items.append({
                                    "package": item_clean,
                                    "category": "excluded_outside_scope",
                                    "icaos": [],
                                    "vendor": m_creator or ("Aircraft / Livery" if is_acft else "Global Tool"),
                                    "scenery_type": "Aircraft" if is_acft else "Utility",
                                    "disk_state": "Immune",
                                    "reason": f"{scope_lbl} — outside scenery scope (100% immune from isolation)."
                                })
                            continue

                        # 3. Resolve Airport ICAOs (matching optimize_flight_mode logic)
                        pkg_icaos = folder_to_icaos.get(item_clean_lower) or folder_to_icaos.get(item_norm)
                        if not pkg_icaos:
                            bundle_icaos = SPECIAL_BUNDLE_MAP.get(item_clean_lower) or SPECIAL_BUNDLE_MAP.get(item_norm)
                            if not bundle_icaos:
                                for bk, bv in SPECIAL_BUNDLE_MAP.items():
                                    if bk in item_clean_lower or bk in item_norm:
                                        bundle_icaos = bv
                                        break
                            if bundle_icaos:
                                pkg_icaos = set(bundle_icaos)
                        if not pkg_icaos:
                            pkg_icaos = resolve_package_icaos(item_clean) or resolve_package_icaos(item_norm)
                        if not pkg_icaos:
                            for t_icao, t_words in [
                                ("EGKK", ["gatwick", "egkk"]),
                                ("EDDF", ["frankfurt", "eddf"]),
                                ("CYVR", ["vancouver", "cyvr"]),
                                ("LFBD", ["bordeaux", "merignac", "lfbd"]),
                                ("LFML", ["marseille", "lfml"]),
                                ("LFKB", ["bastia", "lfkb"]),
                            ]:
                                if any(w in item_clean_lower for w in t_words):
                                    pkg_icaos = {t_icao}
                                    break

                        icaos_sorted = sorted({str(x).upper() for x in (pkg_icaos or []) if x})
                        is_airport_pkg = (
                            bool(icaos_sorted)
                            or (item_clean_lower in third_party_airport_pkgs)
                            or (item_norm in third_party_airport_pkgs)
                            or (item_clean_lower in SPECIAL_BUNDLE_MAP)
                            or (item_norm in SPECIAL_BUNDLE_MAP)
                            or any(k in item_clean_lower for k in ("francevfr", "fvfr", "-airport-", "_airport_", "-airfield-", "-aerodrome-"))
                        )

                        if not is_airport_pkg:
                            # Unrecognized non-airport folder in Community: surface in Unknown / Manual review
                            audit_items.append({
                                "package": item_clean,
                                "category": "unknown_manual_review",
                                "icaos": [],
                                "vendor": m_creator or "Community",
                                "scenery_type": ctype or "Custom",
                                "disk_state": "Disabled (Manual)" if is_disk_disabled else "Kept Safe",
                                "reason": "No airport ICAO resolved and not matched as a standard library/tool — conservatively left untouched for manual review."
                            })
                            continue

                        # Determine vendor & Payware/Freeware badge from ap_by_icao if available
                        primary_ap = ap_by_icao.get(icaos_sorted[0]) if icaos_sorted else None
                        vendor_disp = (primary_ap.get("vendor") if primary_ap else None) or m_creator or "Community"
                        sc_type = "Payware" if (primary_ap and primary_ap.get("is_payware")) else "Freeware"

                        if item_clean_lower in pre_dis_set and is_disk_disabled and not any(k in keep_icaos for k in icaos_sorted):
                            audit_items.append({
                                "package": item_clean,
                                "category": "disabled_off_route",
                                "icaos": icaos_sorted,
                                "vendor": vendor_disp,
                                "scenery_type": sc_type,
                                "disk_state": "Pre-Disabled",
                                "reason": f"Pre-existing manual .disabled state ({', '.join(icaos_sorted) or 'Airport'}) — preserved untouched for lossless rollback."
                            })
                            continue

                        kept_sub = [k for k in icaos_sorted if k in keep_icaos]
                        dis_sub = [k for k in icaos_sorted if k not in keep_icaos]
                        ic_label = ", ".join(icaos_sorted[:5]) + (f" +{len(icaos_sorted) - 5}" if len(icaos_sorted) > 5 else "")

                        if kept_sub:
                            if dep_icao and dep_icao in kept_sub and arr_icao and arr_icao in kept_sub:
                                why_kept = f"Active route Departure & Arrival ({dep_icao} / {arr_icao})"
                            elif dep_icao and dep_icao in kept_sub:
                                why_kept = f"Active route Departure hub ({dep_icao})"
                            elif arr_icao and arr_icao in kept_sub:
                                why_kept = f"Active route Arrival hub ({arr_icao})"
                            elif any(k in route_icaos for k in kept_sub):
                                r_hits = [k for k in kept_sub if k in route_icaos]
                                why_kept = f"Active route / corridor / alternate ({', '.join(r_hits[:4])})"
                            else:
                                why_kept = f"Matched by Base Environment loadout ({', '.join(kept_sub[:4])})"

                            if dis_sub and len(icaos_sorted) > 1:
                                reason_txt = f"Multi-airport bundle: {why_kept} kept active; {len(dis_sub)} off-route BGL(s) isolated."
                                state_txt = "Active (Split BGL)"
                            else:
                                reason_txt = f"{why_kept} — kept enabled."
                                state_txt = "Will Enable" if (is_preview and is_disk_disabled) else "Active"

                            audit_items.append({
                                "package": item_clean,
                                "category": "kept_active_route",
                                "icaos": icaos_sorted,
                                "vendor": vendor_disp,
                                "scenery_type": sc_type,
                                "disk_state": state_txt,
                                "reason": reason_txt
                            })
                        else:
                            state_txt = "Parked (.disabled)" if is_disk_disabled else ("Will Park" if is_preview else "Parked")
                            reason_txt = f"Off-route airport scenery ({ic_label or 'Custom Airport'}) — outside {route_lbl}; {'unloaded (.disabled)' if is_disk_disabled else 'eligible for unloading'} to save RAM/VRAM."
                            audit_items.append({
                                "package": item_clean,
                                "category": "disabled_off_route",
                                "icaos": icaos_sorted,
                                "vendor": vendor_disp,
                                "scenery_type": sc_type,
                                "disk_state": state_txt,
                                "reason": reason_txt
                            })

            # Also include Official / Streamed / Content.xml custom airports (Marketplace Payware & Handcrafted Asobo) not in Community
            for ap in (all_airports or []):
                if not isinstance(ap, dict):
                    continue
                if ap.get("is_default") or str(ap.get("pricing_type") or "").lower() == "default":
                    continue
                ic = str(ap.get("icao") or "").strip().upper()
                if not ic:
                    continue
                srcs = [s for s in (ap.get("all_sources") or []) if isinstance(s, dict) and not s.get("is_default") and not s.get("is_fix_patch")]
                if not srcs:
                    continue
                primary_s = srcs[0]
                fn_raw = str(primary_s.get("folder_name") or ap.get("package_name") or "").strip()
                fn_clean = fn_raw[:-9] if fn_raw.lower().endswith(".disabled") else fn_raw
                if not fn_clean or fn_clean.lower() in seen_pkg_keys:
                    continue
                seen_pkg_keys.add(fn_clean.lower())

                sc_type = "Payware" if ap.get("is_payware") else ("Asobo" if ap.get("is_asobo_official") else "Freeware")
                vendor_disp = str(ap.get("vendor") or "Microsoft / Asobo")
                is_cur_dis = bool(ap.get("is_disabled"))

                if ic in keep_icaos:
                    if ic == dep_icao:
                        why_kept = f"Active route Departure hub ({ic})"
                    elif ic == arr_icao:
                        why_kept = f"Active route Arrival hub ({ic})"
                    elif ic in route_icaos:
                        why_kept = f"Active route / corridor / alternate ({ic})"
                    else:
                        why_kept = f"Matched by Base Environment loadout ({ic})"
                    audit_items.append({
                        "package": fn_clean,
                        "category": "kept_active_route",
                        "icaos": [ic],
                        "vendor": vendor_disp,
                        "scenery_type": sc_type,
                        "disk_state": "Active (Content.xml)",
                        "reason": f"{why_kept} — kept active in Content.xml."
                    })
                else:
                    audit_items.append({
                        "package": fn_clean,
                        "category": "disabled_off_route",
                        "icaos": [ic],
                        "vendor": vendor_disp,
                        "scenery_type": sc_type,
                        "disk_state": "UserDisabled (XML)" if is_cur_dis else ("Will Park (XML)" if is_preview else "UserDisabled (XML)"),
                        "reason": f"Off-route {sc_type} airport ({ic}) — outside {route_lbl}; isolated via Content.xml."
                    })

            cat_order = {
                "kept_active_route": 0,
                "disabled_off_route": 1,
                "unknown_manual_review": 2,
                "kept_shared_library": 3,
                "excluded_outside_scope": 4,
            }
            audit_items.sort(key=lambda x: (cat_order.get(x["category"], 9), x["package"].lower()))

            counts = {
                "total": len(audit_items),
                "disabled_off_route": sum(1 for x in audit_items if x["category"] == "disabled_off_route"),
                "kept_active_route": sum(1 for x in audit_items if x["category"] == "kept_active_route"),
                "kept_shared_library": sum(1 for x in audit_items if x["category"] == "kept_shared_library"),
                "excluded_outside_scope": sum(1 for x in audit_items if x["category"] == "excluded_outside_scope"),
                "unknown_manual_review": sum(1 for x in audit_items if x["category"] == "unknown_manual_review"),
            }

            return json.dumps({
                "status": "ok",
                "is_live_applied": fm_active and not is_preview,
                "is_preview": is_preview,
                "route_summary": route_lbl,
                "counts": counts,
                "items": audit_items
            }, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def restore_all_flight_sceneries(self):
        """1-Click Flight Corridor Reversal: Restores all sceneries disabled by flight mode while preserving pre-existing user manual states."""
        return self.restore_all_sceneries(full_reset=False, fast_cache_patch=True)

    def restore_all_sceneries(self, full_reset=None, skip_rescan=False, fast_cache_patch=False):
        """
        Lossless 1-Click Scenery Restoration Engine:
        - When restoring from Route Isolation (or full_reset=False), preserves packages manually disabled by the user prior to isolation.
        - When full_reset=True (e.g., explicit full library reset / --restore-defaults), re-enables all sceneries across scan folders.
        - 100% aircraft, livery, and utility immunity is enforced in Content.xml, snapshot is cleared, and settings updated.
        - Mini-Batch 16F: fast_cache_patch=True updates AIRPORTS_CACHE in memory and persists OUTPUT_JSON_PATH asynchronously instead of blocking on a full disk run_scan().
        """
        global AIRPORTS_CACHE
        try:
            if self._is_sim_running_guard():
                return json.dumps({
                    "status": "locked_sim_running",
                    "is_sim_running": True,
                    "message": "MSFS RUNNING - SCENERY RESTORATION LOCKED FOR SAFETY."
                }, ensure_ascii=False)

            with self._scenery_mutation_lock:
                if self._is_sim_running_guard():
                    return json.dumps({
                        "status": "locked_sim_running",
                        "is_sim_running": True,
                        "message": "MSFS RUNNING - SCENERY RESTORATION LOCKED FOR SAFETY."
                    }, ensure_ascii=False)

                settings = get_settings()
                scan_paths_cfg = settings.get("scan_paths", [])
                re_enabled_count = 0

                snapshot = load_isolation_snapshot()
                flight_mode_cfg = settings.get('flight_mode', {})

                if full_reset is None:
                    has_isolation_context = bool(
                        (snapshot and isinstance(snapshot, dict))
                        or (isinstance(flight_mode_cfg, dict) and (
                            flight_mode_cfg.get('active')
                            or flight_mode_cfg.get('disabled_folders')
                            or flight_mode_cfg.get('disabled_xml_packages')
                        ))
                    )
                    full_reset = (not has_isolation_context)
                else:
                    full_reset = bool(full_reset)

                flight_disabled_folders = set()
                flight_disabled_xml = set()
                flight_added_xml = set()
                pre_existing_folders = set()
                pre_existing_xml = set()
                disabled_bundle_bgls = []

                if snapshot and isinstance(snapshot, dict):
                    flight_disabled_folders.update(snapshot.get('disabled_folders', []))
                    flight_disabled_xml.update(snapshot.get('disabled_xml_packages', []))
                    flight_added_xml.update(snapshot.get('added_xml_packages', []))
                    pre_existing_folders.update(snapshot.get('pre_existing_disabled_folders', []))
                    pre_existing_xml.update(snapshot.get('pre_existing_disabled_xml', []))
                    disabled_bundle_bgls.extend(snapshot.get('disabled_bundle_bgls', []))

                if isinstance(flight_mode_cfg, dict):
                    flight_disabled_folders.update(flight_mode_cfg.get('disabled_folders', []))
                    flight_disabled_xml.update(flight_mode_cfg.get('disabled_xml_packages', []))
                    flight_added_xml.update(flight_mode_cfg.get('added_xml_packages', []))
                    pre_existing_folders.update(flight_mode_cfg.get('pre_existing_disabled_folders', []))
                    pre_existing_xml.update(flight_mode_cfg.get('pre_existing_disabled_xml', []))
                    for pair in flight_mode_cfg.get('disabled_bundle_bgls', []):
                        if pair not in disabled_bundle_bgls:
                            disabled_bundle_bgls.append(pair)

                flight_disabled_folders_lower = {f.lower() for f in flight_disabled_folders}
                pre_existing_folders_lower = {f.lower() for f in pre_existing_folders}
                all_conflict_sec_lower = _get_enforced_conflict_secondary_packages_lower(settings=settings)
                all_conflict_norm_lower = {re.sub(r'^(community|official)?(fs20|fs24)?-?', '', k) for k in all_conflict_sec_lower}

                # 1. Restore physical packages in Community
                for cfg in scan_paths_cfg:
                    dp = cfg.get('path', '')
                    if not os.path.exists(dp):
                        continue

                    target_dirs = _expand_store_sub_dirs(dp)

                    for td in target_dirs:
                        if not os.path.exists(td):
                            continue
                        try:
                            for item in os.listdir(td):
                                if item.endswith('.disabled'):
                                    item_clean = item[:-9]
                                    item_clean_lower = item_clean.lower()
                                    item_norm = re.sub(r'^(community|official)?(fs20|fs24)?-?', '', item_clean_lower)

                                    # NEVER restore enforced secondary conflict packages!
                                    if item_clean_lower in all_conflict_sec_lower or item_norm in all_conflict_norm_lower:
                                        continue

                                    # Preserve packages manually disabled by the user prior to isolation when full_reset=False
                                    if not full_reset and (item.lower() in pre_existing_folders_lower or item_clean_lower in pre_existing_folders_lower):
                                        continue

                                    dis_p = os.path.join(td, item)
                                    # Never touch protected packages
                                    if is_core_or_library_package(dis_p) or is_core_or_library_package(item_clean):
                                        continue

                                    try:
                                        enable_physical_package(dis_p)
                                        re_enabled_count += 1
                                    except Exception as e:
                                        print(f"Error restoring {dis_p}:", e)
                        except Exception as e:
                            print(f"Error scanning {td} for restore:", e)

                # 2. Re-enable dissociated bundle BGLs
                for item in disabled_bundle_bgls:
                    try:
                        pkg_p = item[0] if isinstance(item, (list, tuple)) else ''
                        b_icao = item[1] if isinstance(item, (list, tuple)) and len(item) > 1 else ''
                        if pkg_p and b_icao:
                            set_package_state_for_icao(pkg_p, b_icao, should_enable=True)
                    except Exception as bgl_e:
                        print(f"Error restoring bundle BGL: {bgl_e}")

                # 3. Restore MSFS Content.xml safely (restoring flight mode modifications)
                update_msfs_content_xml(
                    restore_flight_mode=True,
                    flight_disabled_xml=flight_disabled_xml,
                    flight_added_xml=flight_added_xml,
                    pre_existing_disabled_xml=pre_existing_xml,
                    full_reset=full_reset
                )

                # 4. Conflict Prevention Safeguard: Ensure secondary conflicting packages remain disabled
                auto_resolve_known_conflicts()

                # 5. Sanitize MSFS Content.xml unconditionally (forces all aircraft, liveries and utilities to Activated)
                sanitize_msfs_content_xml()

                # 6. Clear snapshot and flight mode state
                clear_isolation_snapshot()
                settings['active_loadout_id'] = 'ALL'
                settings['flight_mode'] = {
                    'active': False,
                    'icaos': [],
                    'dep_icao': '',
                    'arr_icao': '',
                    'rotation_icaos': [],
                    'route_chain_str': '',
                    'dispatch_rotation': None,
                    'kept_scenery_count': 0,
                    'scope_mode': 'DIRECT',
                    'include_alternates': True,
                    'ram_saved_gb': '',
                    'vram_saved_mb': 0,
                    'profile': 'DIRECT',
                    'alternates': [],
                    'simbrief_flight': None,
                    'disabled_count': 0,
                    'disabled_folders': [],
                    'disabled_xml_packages': [],
                    'added_xml_packages': [],
                    'disabled_bundle_bgls': []
                }
                settings['pending_auto_restore'] = False
                save_settings(settings)

                if skip_rescan:
                    airports = []
                elif fast_cache_patch:
                    cached_aps = AIRPORTS_CACHE if (isinstance(AIRPORTS_CACHE, list) and AIRPORTS_CACHE) else None
                    if cached_aps is None and os.path.exists(OUTPUT_JSON_PATH):
                        try:
                            with open(OUTPUT_JSON_PATH, 'r', encoding='utf-8') as f:
                                loaded_aps = json.load(f)
                            if isinstance(loaded_aps, list) and loaded_aps:
                                cached_aps = loaded_aps
                        except Exception:
                            cached_aps = None

                    if isinstance(cached_aps, list) and cached_aps:
                        pre_xml_lower = {str(x).strip().lower() for x in pre_existing_xml if x}
                        for ap in cached_aps:
                            if not isinstance(ap, dict):
                                continue
                            sources = ap.get('all_sources') or []
                            custom_sources = [
                                s for s in sources
                                if isinstance(s, dict)
                                and not s.get('is_fix_patch')
                                and not (s.get('is_default') or s.get('pricing_type') == 'Default' or str(s.get('folder_name', '')).startswith('msfs-default-'))
                            ]
                            raw_pt = str(ap.get('pricing_type') or 'Default').strip().lower()
                            is_custom_ap = bool(custom_sources) or (raw_pt != 'default' and not ap.get('is_default'))
                            if not is_custom_ap:
                                continue

                            any_enabled = False
                            for s in custom_sources:
                                fn_raw = str(s.get('folder_name') or '')
                                fn_clean = fn_raw[:-9] if fn_raw.lower().endswith('.disabled') else fn_raw
                                fn_clean_lower = fn_clean.lower()
                                fn_norm = re.sub(r'^(community|official)?(fs20|fs24)?-?', '', fn_clean_lower)
                                is_conflict_sec = (fn_clean_lower in all_conflict_sec_lower or fn_norm in all_conflict_norm_lower)
                                is_pre_dis = (not full_reset) and (
                                    fn_raw.lower() in pre_existing_folders_lower
                                    or fn_clean_lower in pre_existing_folders_lower
                                    or fn_clean_lower in pre_xml_lower
                                    or fn_norm in pre_xml_lower
                                )
                                should_stay_disabled = is_conflict_sec or is_pre_dis
                                s['is_disabled'] = should_stay_disabled
                                if not should_stay_disabled:
                                    any_enabled = True
                                    if fn_raw.lower().endswith('.disabled'):
                                        s['folder_name'] = fn_clean
                                    sp = str(s.get('path') or '')
                                    if sp.lower().endswith('.disabled'):
                                        s['path'] = sp[:-9]
                            if custom_sources:
                                ap['is_disabled'] = not any_enabled
                            else:
                                pkg_raw = str(ap.get('package_name') or '')
                                pkg_clean = pkg_raw[:-9] if pkg_raw.lower().endswith('.disabled') else pkg_raw
                                pkg_l = pkg_clean.lower()
                                pkg_norm = re.sub(r'^(community|official)?(fs20|fs24)?-?', '', pkg_l)
                                is_conflict_sec = (pkg_l in all_conflict_sec_lower or pkg_norm in all_conflict_norm_lower)
                                is_pre_dis = (not full_reset) and (pkg_l in pre_existing_folders_lower or pkg_l in pre_xml_lower or pkg_norm in pre_xml_lower)
                                ap['is_disabled'] = (is_conflict_sec or is_pre_dis)

                        AIRPORTS_CACHE = cached_aps
                        airports = cached_aps
                        Api._invalidate_scenery_caches()

                        def _persist_restored_cache_async(snapshot_json_str):
                            try:
                                tmp_p = OUTPUT_JSON_PATH + '.tmp'
                                with open(tmp_p, 'w', encoding='utf-8') as f_out:
                                    f_out.write(snapshot_json_str)
                                try:
                                    os.replace(tmp_p, OUTPUT_JSON_PATH)
                                except Exception:
                                    if os.path.exists(OUTPUT_JSON_PATH):
                                        os.remove(OUTPUT_JSON_PATH)
                                    os.rename(tmp_p, OUTPUT_JSON_PATH)
                            except Exception as _pe:
                                print(f"[Restore Cache Sync] Async persist warning: {_pe}")

                        try:
                            payload_str = json.dumps(cached_aps, separators=(',', ':'), ensure_ascii=False)
                            Api._AIRPORTS_JSON_CACHE = payload_str
                            threading.Thread(
                                target=_persist_restored_cache_async,
                                args=(payload_str,),
                                daemon=True
                            ).start()
                        except Exception:
                            pass
                    else:
                        airports = run_scan()
                        AIRPORTS_CACHE = airports
                        Api._invalidate_scenery_caches()
                else:
                    airports = run_scan()
                    AIRPORTS_CACHE = airports
                    Api._invalidate_scenery_caches()

                return json.dumps({
                    "status": "ok",
                    "re_enabled_count": re_enabled_count,
                    "airports": airports
                }, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)})

    def browse_folder(self, initial_directory=""):
        try:
            window = webview.windows[0]
            valid_dir = ""
            if initial_directory and isinstance(initial_directory, str):
                cleaned = initial_directory.strip().strip('"').strip("'")
                if cleaned:
                    norm = os.path.normpath(cleaned)
                    if os.path.isdir(norm):
                        valid_dir = norm
                    elif os.path.isfile(norm):
                        valid_dir = os.path.dirname(norm)
                    else:
                        parent = os.path.dirname(norm)
                        while parent and parent != norm:
                            if os.path.isdir(parent):
                                valid_dir = parent
                                break
                            norm = parent
                            parent = os.path.dirname(norm)

            if not valid_dir or not os.path.exists(valid_dir):
                valid_dir = os.path.expanduser("~")

            valid_dir = os.path.abspath(valid_dir)
            folder_dlg_type = getattr(getattr(webview, "FileDialog", None), "FOLDER", webview.FOLDER_DIALOG)
            result = window.create_file_dialog(folder_dlg_type, directory=valid_dir)
            if result and len(result) > 0:
                selected = result[0] if isinstance(result, (list, tuple)) else str(result)
                if os.path.isfile(selected):
                    selected = os.path.dirname(selected)
                return selected
        except Exception as e:
            print("Folder dialog error:", e)
        return ""

    def open_legal_folder(self):
        try:
            legal_dir = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "SceneryX", "legal")
            if not os.path.exists(legal_dir):
                os.makedirs(legal_dir, exist_ok=True)
            os.startfile(legal_dir)
            return json.dumps({"status": "ok"})
        except Exception as e:
            print("Error in open_legal_folder:", e)
            return json.dumps({"status": "error", "message": str(e)})

    def open_folder(self, path):
        try:
            if not path:
                return False
            path = os.path.expandvars(path)

            # 1. Direct path exists
            if os.path.exists(path):
                os.startfile(path)
                return True

            # 2. Try with .disabled suffix if disabled
            if not path.endswith('.disabled') and os.path.exists(path + '.disabled'):
                os.startfile(path + '.disabled')
                return True

            # 3. Try without .disabled suffix if path ends with .disabled
            if path.endswith('.disabled') and os.path.exists(path[:-9]):
                os.startfile(path[:-9])
                return True

            # 4. Fallback: Open parent directory (Community or StreamedPackages)
            parent_dir = os.path.dirname(path)
            if parent_dir and os.path.exists(parent_dir):
                os.startfile(parent_dir)
                return True

            # 5. Fallback for active simulator StreamedPackages or primary Community folder (dynamic, never hardcoded)
            active_sim_open = get_active_sim()
            if active_sim_open == "2024":
                local_appdata = os.getenv('LOCALAPPDATA', '')
                streamed_dir = os.path.join(local_appdata, r'Packages\Microsoft.Limitless_8wekyb3d8bbwe\LocalCache\Packages\StreamedPackages')
                if os.path.exists(streamed_dir):
                    os.startfile(streamed_dir)
                    return True
            for sp_cfg in (get_settings().get('scan_paths') or []):
                if isinstance(sp_cfg, dict) and sp_cfg.get('enabled', True):
                    cand_p = sp_cfg.get('path', '')
                    if cand_p and os.path.isdir(cand_p):
                        os.startfile(cand_p)
                        return True

            return False
        except Exception as e:
            print("Error in open_folder:", e)
            return False

    def _extract_archive_files(self, archive_path_or_bytes, ext, gsx_dir, icao="", replace_existing=False):
        import shutil
        import tempfile
        import subprocess
        import zipfile

        installed_files = []
        with tempfile.TemporaryDirectory() as temp_dir:
            archive_file_path = None
            if isinstance(archive_path_or_bytes, bytes):
                archive_file_path = os.path.join(temp_dir, f"temp_input{ext}")
                with open(archive_file_path, "wb") as f:
                    f.write(archive_path_or_bytes)
            else:
                archive_file_path = archive_path_or_bytes

            extracted_ok = False

            # 1. Try zipfile if .zip
            if ext == '.zip':
                try:
                    with zipfile.ZipFile(archive_file_path, 'r') as zip_ref:
                        zip_ref.extractall(temp_dir)
                        extracted_ok = True
                except Exception as e:
                    print("Zipfile extraction failed, trying fallback:", e)

            # 2. Try 7-Zip (7z.exe) if available (extracts .rar, .7z, .zip, etc.)
            if not extracted_ok:
                seven_zip_paths = [
                    r"C:\Program Files\7-Zip\7z.exe",
                    r"C:\Program Files (x86)\7-Zip\7z.exe",
                    shutil.which("7z"),
                    shutil.which("7za")
                ]
                seven_zip = next((p for p in seven_zip_paths if p and os.path.exists(p)), None)
                if seven_zip:
                    try:
                        res = subprocess.run([seven_zip, "x", archive_file_path, f"-o{temp_dir}", "-y"], capture_output=True, text=True, encoding='utf-8', errors='replace', creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
                        if res.returncode == 0:
                            extracted_ok = True
                        else:
                            print("7z.exe stderr:", res.stderr)
                    except Exception as e:
                        print("7z.exe extraction error:", e)

            # 3. Universal Windows tar.exe fallback (.rar, .7z, .zip, .tar, etc.)
            if not extracted_ok:
                tar_exe = shutil.which("tar") or r"C:\Windows\System32\tar.exe"
                if os.path.exists(tar_exe):
                    try:
                        res = subprocess.run([tar_exe, "-xf", archive_file_path, "-C", temp_dir], capture_output=True, text=True, encoding='utf-8', errors='replace', creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
                        if res.returncode == 0:
                            extracted_ok = True
                        else:
                            print("tar.exe stderr:", res.stderr)
                    except Exception as e:
                        print("tar.exe extraction error:", e)

            # 4. Clean up old GSX files for this ICAO ONLY if replace_existing is True
            target_icao = (icao or '').upper().strip()
            if replace_existing and target_icao and len(target_icao) >= 3:
                try:
                    for existing_f in os.listdir(gsx_dir):
                        if existing_f.lower() == 'configuration.ini':
                            continue
                        fp = os.path.join(gsx_dir, existing_f)
                        f_icao = extract_icao_from_gsx_filename(existing_f, valid_icaos={target_icao}, file_path=fp)
                        if f_icao == target_icao:
                            try:
                                if os.path.isfile(fp):
                                    os.remove(fp)
                                    print(f"Cleaned up old GSX profile for {target_icao}: {existing_f}")
                            except Exception as e:
                                print(f"Could not remove old GSX file {existing_f}:", e)
                except Exception as e:
                    print("Error during GSX profile cleanup:", e)

            # 5. Walk temp_dir for .ini or .py files
            for root, dirs, files in os.walk(temp_dir):
                for f in files:
                    f_lower = f.lower()
                    if (f_lower.endswith('.ini') or f_lower.endswith('.py')) and f_lower != 'configuration.ini':
                        src_p = os.path.join(root, f)
                        target_p = os.path.join(gsx_dir, f)
                        shutil.copy2(src_p, target_p)
                        installed_files.append(f)

        return installed_files

    def evaluate_incoming_gsx_profile(self, icao="", file_path="", base64_data="", filename=""):
        try:
            import base64
            import zipfile
            import io
            
            settings = get_settings()
            gsx_dir = settings.get("gsx_profile_path", get_default_gsx_path())
            
            content_str = ""
            actual_filename = filename or (os.path.basename(file_path) if file_path else "profile.ini")
            incoming_companions = []
            
            if base64_data:
                if "," in base64_data:
                    base64_data = base64_data.split(",", 1)[1]
                file_bytes = base64.b64decode(base64_data)
                ext = os.path.splitext(actual_filename)[1].lower()
                if ext in ['.zip', '.rar', '.7z', '.tar', '.gz']:
                    try:
                        with zipfile.ZipFile(io.BytesIO(file_bytes)) as zf:
                            for zname in zf.namelist():
                                zn_base = os.path.basename(zname)
                                if not zn_base or zn_base.lower() == 'configuration.ini':
                                    continue
                                if zn_base.lower().endswith('.py'):
                                    incoming_companions.append(zn_base)
                            for zname in zf.namelist():
                                if zname.lower().endswith('.ini') and not zname.lower().endswith('configuration.ini'):
                                    content_str = zf.read(zname).decode('utf-8', errors='ignore')
                                    actual_filename = os.path.basename(zname)
                                    break
                    except Exception: pass
                else:
                    content_str = file_bytes.decode('utf-8', errors='ignore')
            elif file_path and os.path.exists(file_path):
                ext = os.path.splitext(file_path)[1].lower()
                if ext == '.zip':
                    try:
                        with zipfile.ZipFile(file_path) as zf:
                            for zname in zf.namelist():
                                zn_base = os.path.basename(zname)
                                if not zn_base or zn_base.lower() == 'configuration.ini':
                                    continue
                                if zn_base.lower().endswith('.py'):
                                    incoming_companions.append(zn_base)
                            for zname in zf.namelist():
                                if zname.lower().endswith('.ini') and not zname.lower().endswith('configuration.ini'):
                                    content_str = zf.read(zname).decode('utf-8', errors='ignore')
                                    actual_filename = os.path.basename(zname)
                                    break
                    except Exception: pass
                else:
                    try:
                        with open(file_path, 'r', encoding='utf-8', errors='ignore') as fh:
                            content_str = fh.read()
                    except Exception: pass
            
            from scanner import parse_single_gsx_ini, evaluate_gsx_studio_match, extract_icao_from_gsx_filename, OUTPUT_JSON_PATH
            parsed_incoming = parse_single_gsx_ini(content_str, filename=actual_filename, file_path=file_path)
            if incoming_companions:
                parsed_incoming['companion_files'] = incoming_companions
                parsed_incoming['has_python_script'] = True
            
            target_icao = (icao or '').upper().strip()
            detected_icao = extract_icao_from_gsx_filename(actual_filename, file_path=file_path)
            if not target_icao:
                target_icao = (detected_icao or "").upper().strip()
            
            # Load airport from installed_airports.json
            installed_map = {}
            if os.path.exists(OUTPUT_JSON_PATH):
                try:
                    with open(OUTPUT_JSON_PATH, 'r', encoding='utf-8') as f:
                        installed_list = json.load(f)
                        installed_map = {ap['icao']: ap for ap in installed_list if isinstance(ap, dict) and 'icao' in ap}
                except Exception: pass
            
            ap = installed_map.get(target_icao)
            status, reason = evaluate_gsx_studio_match(parsed_incoming, ap)
            parsed_incoming['status'] = status
            parsed_incoming['reason'] = reason
            
            # Get existing active files for target_icao (bundled so .ini + .py companion appear as 1 profile)
            existing_active = []
            if gsx_dir and os.path.exists(gsx_dir) and target_icao:
                raw_active_entries = []
                for f in os.listdir(gsx_dir):
                    if f.lower() == 'configuration.ini' or f.endswith('.disabled') or f.lower().endswith('_handler.py'):
                        continue
                    if not f.lower().endswith(('.ini', '.py')):
                        continue
                    fp = os.path.join(gsx_dir, f)
                    f_icao = extract_icao_from_gsx_filename(f, valid_icaos={target_icao}, file_path=fp)
                    if f_icao == target_icao:
                        raw_active_entries.append({'filename': f, 'is_disabled': False})
                for b_entry in bundle_gsx_files(raw_active_entries):
                    f = b_entry['filename']
                    fp = os.path.join(gsx_dir, f)
                    try:
                        with open(fp, 'r', encoding='utf-8', errors='ignore') as fh:
                            f_content = fh.read()
                    except Exception:
                        f_content = ""
                    p_exist = parse_single_gsx_ini(f_content, filename=f, file_path=fp)
                    p_exist['companion_files'] = b_entry.get('companion_files', [])
                    p_exist['has_python_script'] = b_entry.get('has_python_script', False)
                    e_status, e_reason = evaluate_gsx_studio_match(p_exist, ap)
                    p_exist['status'] = e_status
                    p_exist['reason'] = e_reason
                    existing_active.append(p_exist)
            
            active_scenery = None
            if ap:
                active_src = next((s for s in ap.get('all_sources', []) if not s.get('is_disabled') and not s.get('is_fix_patch') and not s.get('is_addon')), None)
                active_scenery = {
                    'vendor': (active_src.get('vendor') if active_src else ap.get('vendor')) or ap.get('vendor') or 'Unknown',
                    'version': (active_src.get('version') if active_src else ap.get('version')) or ap.get('version') or '',
                    'package_name': (active_src.get('folder_name') if active_src else ap.get('package_name')) or ap.get('package_name') or '',
                    'pricing_type': ap.get('pricing_type', 'Default')
                }
            
            return json.dumps({
                "status": "ok",
                "target_icao": target_icao,
                "detected_icao": detected_icao,
                "incoming": parsed_incoming,
                "existing_active": existing_active,
                "active_scenery": active_scenery
            }, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)})

    def sync_airport_gsx_in_json(self, icao, has_profile, filename=None, file_path=None):
        target_icao = (icao or '').upper().strip()
        if not target_icao:
            return None

        updated_ap = None
        json_paths = [OUTPUT_JSON_PATH]
        if not getattr(sys, 'frozen', False):
            local_json = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'installed_airports.json')
            if os.path.exists(local_json) and os.path.abspath(local_json) != os.path.abspath(OUTPUT_JSON_PATH):
                json_paths.append(local_json)

        for j_path in json_paths:
            if os.path.exists(j_path):
                try:
                    with open(j_path, 'r', encoding='utf-8') as f:
                        airports = json.load(f)
                    changed = False
                    for ap in airports:
                        if ap.get('icao') == target_icao:
                            old_has = bool(ap.get('has_gsx_profile'))
                            old_file = ap.get('gsx_profile_filename')
                            if old_has != has_profile or old_file != filename:
                                ap['has_gsx_profile'] = bool(has_profile)
                                if has_profile and filename:
                                    ap['gsx_profile_filename'] = filename
                                    ap['gsx_ini_file'] = filename
                                    if file_path:
                                        ap['gsx_profile_path'] = file_path
                                else:
                                    ap['has_gsx_profile'] = False
                                    ap.pop('gsx_profile_filename', None)
                                    ap.pop('gsx_ini_file', None)
                                    ap.pop('gsx_profile_path', None)
                                changed = True
                            if not updated_ap:
                                updated_ap = ap
                            break
                    if changed:
                        tmp_p = j_path + '.tmp'
                        with open(tmp_p, 'w', encoding='utf-8') as f:
                            json.dump(airports, f, ensure_ascii=False)
                        os.replace(tmp_p, j_path)
                        Api._invalidate_scenery_caches()
                except Exception as e:
                    print(f"Error syncing {j_path} for {target_icao}:", e)

        return updated_ap

    def install_gsx_profile(self, icao="", file_path="", base64_data="", filename="", replace_existing=False):
        import shutil
        import base64
        
        settings = get_settings()
        gsx_dir = settings.get("gsx_profile_path", get_default_gsx_path())
        
        if not os.path.exists(gsx_dir):
            os.makedirs(gsx_dir, exist_ok=True)
            
        installed_files = []
        target_icao = (icao or '').upper().strip()
        
        try:
            # Clean up all existing old GSX profile files for this ICAO to guarantee NO active duplicates or lingering disabled files
            if target_icao and len(target_icao) >= 3:
                try:
                    for existing_f in os.listdir(gsx_dir):
                        if existing_f.lower() == 'configuration.ini':
                            continue
                        fp = os.path.join(gsx_dir, existing_f)
                        f_icao = extract_icao_from_gsx_filename(existing_f, valid_icaos={target_icao}, file_path=fp)
                        if f_icao == target_icao:
                            try:
                                if os.path.isfile(fp):
                                    os.remove(fp)
                            except Exception: pass
                except Exception: pass

            # 1. Base64 dropped file handling
            if base64_data and filename:
                if "," in base64_data:
                    base64_data = base64_data.split(",", 1)[1]
                    
                file_bytes = base64.b64decode(base64_data)
                ext = os.path.splitext(filename)[1].lower()
                
                if ext in ['.zip', '.rar', '.7z', '.tar', '.gz']:
                    installed_files = self._extract_archive_files(file_bytes, ext, gsx_dir, icao=target_icao, replace_existing=replace_existing)
                elif ext in ['.ini', '.py']:
                    if filename and filename.lower() != 'configuration.ini':
                        target_p = os.path.join(gsx_dir, filename)
                        with open(target_p, 'wb') as f:
                            f.write(file_bytes)
                        installed_files.append(filename)

            # 2. File path handling (from file picker or file.path)
            elif file_path:
                if not os.path.exists(file_path):
                    return json.dumps({"status": "error", "message": f"File not found: {file_path}"})
                    
                ext = os.path.splitext(file_path)[1].lower()
                if ext in ['.zip', '.rar', '.7z', '.tar', '.gz']:
                    installed_files = self._extract_archive_files(file_path, ext, gsx_dir, icao=target_icao, replace_existing=replace_existing)
                elif ext in ['.ini', '.py']:
                    fname = os.path.basename(file_path)
                    if fname and fname.lower() != 'configuration.ini':
                        target_p = os.path.join(gsx_dir, fname)
                        shutil.copy2(file_path, target_p)
                        installed_files.append(fname)

                        # Also copy any companion .py or _handler.py files located in the same directory
                        src_dir = os.path.dirname(file_path)
                        stem = os.path.splitext(fname)[0].lower()
                        norm_stem = _normalize_gsx_stem(stem)
                        try:
                            for sibling in os.listdir(src_dir):
                                s_lower = sibling.lower()
                                if s_lower == fname.lower() or s_lower == 'configuration.ini':
                                    continue
                                if s_lower.endswith('.py'):
                                    s_stem = os.path.splitext(s_lower)[0]
                                    s_norm = _normalize_gsx_stem(s_stem)
                                    s_icao = extract_icao_from_gsx_filename(sibling, valid_icaos={target_icao} if target_icao else None, file_path=os.path.join(src_dir, sibling))
                                    if (stem in s_stem or s_stem in stem or
                                        s_stem.replace('_', '-') == stem.replace('_', '-') or
                                        s_stem.replace('-', '_') == stem.replace('-', '_') or
                                        (norm_stem and s_norm and (norm_stem in s_norm or s_norm in norm_stem)) or
                                        (target_icao and s_icao == target_icao)):
                                        s_target = os.path.join(gsx_dir, sibling)
                                        shutil.copy2(os.path.join(src_dir, sibling), s_target)
                                        installed_files.append(sibling)
                        except Exception as e:
                            print(f"Error copying companion GSX files from {src_dir}:", e)

            # 3. No path/data provided -> Open File Dialog
            else:
                try:
                    window = webview.windows[0]
                    result = window.create_file_dialog(
                        webview.OPEN_DIALOG,
                        allow_multiple=False,
                        file_types=('GSX Profiles & Archives (*.zip;*.rar;*.7z;*.ini;*.py)', 'All files (*.*)')
                    )
                    if result and len(result) > 0:
                        return self.install_gsx_profile(icao=icao, file_path=result[0], replace_existing=replace_existing)
                except Exception as e:
                    return json.dumps({"status": "error", "message": str(e)})

            if not installed_files:
                return json.dumps({"status": "error", "message": "No valid GSX profile file (.ini or .py) found in this archive."})

            # Fast in-place sync of installed_airports.json
            updated_ap = None
            if target_icao:
                ini_f = next((f for f in installed_files if f.lower().endswith('.ini')), (installed_files[0] if installed_files else None))
                updated_ap = self.sync_airport_gsx_in_json(target_icao, True, ini_f, os.path.join(gsx_dir, ini_f) if ini_f else None)

            audit_data = audit_all_gsx_profiles(gsx_dir=gsx_dir)
            return json.dumps({
                "status": "ok",
                "installed_files": installed_files,
                "target_icao": target_icao,
                "airport": updated_ap,
                "audit": audit_data
            }, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)})

    def check_airport_gsx_status(self, icao):
        try:
            target_icao = (icao or '').upper().strip()
            if not target_icao:
                return json.dumps({"status": "error", "message": "No ICAO provided"})
            settings = get_settings()
            gsx_dir = settings.get("gsx_profile_path", get_default_gsx_path())
            audit = audit_single_airport_gsx(target_icao, gsx_dir=gsx_dir)
            has_profile = (audit.get('status') == 'MATCHED') or bool([f for f in audit.get('files', []) if not f.get('is_disabled')])
            active_file = next((f for f in audit.get('files', []) if not f.get('is_disabled')), None)
            filename = active_file['filename'] if active_file else None

            # Sync into installed_airports.json
            self.sync_airport_gsx_in_json(target_icao, has_profile, filename, active_file.get('path', '') if active_file else None)

            return json.dumps({
                "status": "ok",
                "icao": target_icao,
                "has_gsx_profile": has_profile,
                "audit": audit
            }, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)})

    def install_bundled_gsx_profile(self, icao):
        try:
            target_icao = (icao or '').upper().strip()
            if not target_icao:
                return json.dumps({"status": "error", "message": "No ICAO provided"})

            ini_path = None
            if os.path.exists(OUTPUT_JSON_PATH):
                try:
                    with open(OUTPUT_JSON_PATH, 'r', encoding='utf-8') as f:
                        airports = json.load(f)
                    for ap in airports:
                        if ap.get('icao') == target_icao:
                            b_prof = ap.get('bundled_gsx_profile')
                            if b_prof and b_prof.get('ini_path') and os.path.exists(b_prof['ini_path']):
                                ini_path = b_prof['ini_path']
                            break
                except Exception as e:
                    print("Error reading airports JSON for bundled GSX:", e)

            # Fallback direct scan of packages if not in JSON yet
            if not ini_path and os.path.exists(OUTPUT_JSON_PATH):
                try:
                    with open(OUTPUT_JSON_PATH, 'r', encoding='utf-8') as f:
                        airports = json.load(f)
                    for ap in airports:
                        if ap.get('icao') == target_icao:
                            for s in ap.get('all_sources', []):
                                pkg_p = s.get('package_path')
                                if pkg_p and os.path.exists(pkg_p):
                                    found_b = find_bundled_gsx(pkg_p, icao=target_icao)
                                    if found_b and os.path.exists(found_b['ini_path']):
                                        ini_path = found_b['ini_path']
                                        break
                            if ini_path:
                                break
                except Exception:
                    pass

            if not ini_path or not os.path.exists(ini_path):
                return json.dumps({"status": "error", "message": f"No official bundled GSX profile found on disk for {target_icao}."})

            res_str = self.install_gsx_profile(icao=target_icao, file_path=ini_path, replace_existing=True)
            res = json.loads(res_str) if isinstance(res_str, str) else res_str

            # Update bundled_gsx_profile.is_installed in installed_airports.json
            if res.get('status') == 'ok':
                json_paths = [OUTPUT_JSON_PATH]
                if not getattr(sys, 'frozen', False):
                    local_json = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'installed_airports.json')
                    if os.path.exists(local_json) and os.path.abspath(local_json) != os.path.abspath(OUTPUT_JSON_PATH):
                        json_paths.append(local_json)

                for j_path in json_paths:
                    if os.path.exists(j_path):
                        try:
                            with open(j_path, 'r', encoding='utf-8') as f:
                                airports = json.load(f)
                            for ap in airports:
                                if ap.get('icao') == target_icao:
                                    if ap.get('bundled_gsx_profile'):
                                        ap['bundled_gsx_profile']['is_installed'] = True
                                    break
                            tmp_p = j_path + '.tmp'
                            with open(tmp_p, 'w', encoding='utf-8') as f:
                                json.dump(airports, f, ensure_ascii=False)
                            os.replace(tmp_p, j_path)
                        except Exception as e:
                            print(f"Error updating bundled_gsx_profile.is_installed in {j_path}:", e)

            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)})

    def scan_gsx_audit(self):
        try:
            settings = get_settings()
            gsx_dir = settings.get("gsx_profile_path", get_default_gsx_path())
            audit_data = audit_all_gsx_profiles(gsx_dir=gsx_dir)
            return json.dumps({"status": "ok", "data": audit_data}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)})

    def _get_gsx_bundle_filenames(self, gsx_dir, target_icao, target_filename):
        """
        Returns the set of all filenames in gsx_dir (primary .ini + companion .py/_handler.py)
        that belong to the same profile bundle as target_filename.
        """
        bundle_set = {target_filename}
        if not gsx_dir or not os.path.exists(gsx_dir) or not target_filename:
            return bundle_set

        t_clean = target_filename[:-9] if target_filename.lower().endswith('.disabled') else target_filename
        t_stem = os.path.splitext(t_clean)[0].lower()
        t_norm = _normalize_gsx_stem(t_stem)
        bundle_set.add(t_clean)
        bundle_set.add(t_clean + '.disabled')

        icao_entries = []
        for f in os.listdir(gsx_dir):
            f_low = f.lower()
            if f_low == 'configuration.ini' or f_low.startswith('configuration'):
                continue
            if not (f_low.endswith('.ini') or f_low.endswith('.py') or f_low.endswith('.disabled')):
                continue
            fp = os.path.join(gsx_dir, f)
            f_clean = f[:-9] if f_low.endswith('.disabled') else f
            f_stem = os.path.splitext(f_clean)[0].lower()
            f_norm = _normalize_gsx_stem(f_stem)
            if f == target_filename or f_clean == t_clean or f_stem == t_stem or f_stem.startswith(t_stem) or t_stem.startswith(f_stem) or (t_norm and f_norm and (f_norm == t_norm or f_norm.startswith(t_norm + '-') or t_norm.startswith(f_norm + '-'))):
                bundle_set.add(f)
                bundle_set.add(f_clean)
                bundle_set.add(f_clean + '.disabled')
            if target_icao and len(target_icao) >= 3:
                f_icao = extract_icao_from_gsx_filename(f, valid_icaos={target_icao}, file_path=fp)
                if f_icao == target_icao:
                    icao_entries.append({'filename': f, 'is_disabled': f_low.endswith('.disabled')})

        if icao_entries:
            bundled = bundle_gsx_files(icao_entries)
            for b_e in bundled:
                b_fn = b_e['filename']
                b_clean = b_fn[:-9] if b_fn.lower().endswith('.disabled') else b_fn
                comps = b_e.get('companion_files', [])
                all_in_b = [b_fn, b_clean, b_clean + '.disabled']
                for c in comps:
                    c_clean = c[:-9] if c.lower().endswith('.disabled') else c
                    all_in_b.extend([c, c_clean, c_clean + '.disabled'])
                if target_filename in all_in_b or t_clean in all_in_b:
                    bundle_set.update(all_in_b)

        return bundle_set

    def resolve_gsx_duplicate(self, icao, active_filename, disable_filename=None):
        try:
            settings = get_settings()
            gsx_dir = settings.get("gsx_profile_path", get_default_gsx_path())
            if not gsx_dir or not os.path.exists(gsx_dir):
                return json.dumps({"status": "error", "message": "GSX directory not found."})

            target_icao = (icao or '').upper().strip()
            if not target_icao or len(target_icao) < 3:
                target_icao = extract_icao_from_gsx_filename(active_filename, file_path=os.path.join(gsx_dir, active_filename)) or ''

            keep_bundle = self._get_gsx_bundle_filenames(gsx_dir, target_icao, active_filename)

            # Enable all files belonging to active_filename's bundle (.ini + companion .py)
            for f in list(os.listdir(gsx_dir)):
                if f in keep_bundle and f.endswith('.disabled'):
                    fp = os.path.join(gsx_dir, f)
                    new_active_name = f[:-9]
                    new_active_path = os.path.join(gsx_dir, new_active_name)
                    if os.path.exists(fp):
                        safe_rename_path(fp, new_active_path)
                    keep_bundle.add(new_active_name)
                    if f == active_filename:
                        active_filename = new_active_name

            # If disable_filename specified, disable that specific bundle
            if disable_filename:
                dis_bundle = self._get_gsx_bundle_filenames(gsx_dir, target_icao, disable_filename) - keep_bundle
                for f in list(os.listdir(gsx_dir)):
                    if f in dis_bundle and not f.endswith('.disabled'):
                        dis_path = os.path.join(gsx_dir, f)
                        if os.path.exists(dis_path):
                            target_dis = dis_path + '.disabled'
                            safe_rename_path(dis_path, target_dis)
            else:
                # Disable all other active profiles for this ICAO (preserving companion .py files of active_filename)
                if target_icao and len(target_icao) >= 3:
                    for f in list(os.listdir(gsx_dir)):
                        if f in keep_bundle or f.lower() == 'configuration.ini' or f.endswith('.disabled'):
                            continue
                        if not f.lower().endswith(('.ini', '.py')):
                            continue
                        fp = os.path.join(gsx_dir, f)
                        f_icao = extract_icao_from_gsx_filename(f, valid_icaos={target_icao}, file_path=fp)
                        if f_icao == target_icao:
                            dest_fp = fp + '.disabled'
                            try:
                                safe_rename_path(fp, dest_fp)
                            except Exception as e:
                                print(f"Error disabling GSX file {f}:", e)

            audit_data = audit_all_gsx_profiles(gsx_dir=gsx_dir)
            return json.dumps({"status": "ok", "data": audit_data}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)})

    def enable_gsx_profile(self, icao, filename):
        try:
            settings = get_settings()
            gsx_dir = settings.get("gsx_profile_path", get_default_gsx_path())
            if not gsx_dir or not os.path.exists(gsx_dir):
                return json.dumps({"status": "error", "message": "GSX directory not found."})

            target_icao = (icao or '').upper().strip()
            if not target_icao or len(target_icao) < 3:
                target_icao = extract_icao_from_gsx_filename(filename, file_path=os.path.join(gsx_dir, filename)) or ''

            enable_bundle = self._get_gsx_bundle_filenames(gsx_dir, target_icao, filename)

            # Disable any other active profile for this ICAO first ONLY if target_icao is valid
            if target_icao and len(target_icao) >= 3:
                for f in list(os.listdir(gsx_dir)):
                    if f.lower() == 'configuration.ini' or f.endswith('.disabled') or f in enable_bundle:
                        continue
                    if not f.lower().endswith(('.ini', '.py')):
                        continue
                    fp = os.path.join(gsx_dir, f)
                    f_icao = extract_icao_from_gsx_filename(f, valid_icaos={target_icao}, file_path=fp)
                    if f_icao == target_icao:
                        dest_fp = fp + '.disabled'
                        try:
                            safe_rename_path(fp, dest_fp)
                        except Exception as e:
                            print(f"Error disabling GSX file {f}:", e)

            # Now enable target file and any companion scripts (.py.disabled, _handler.py.disabled)
            stem = filename[:-9] if filename.lower().endswith('.disabled') else filename
            target_ini_name = stem if (stem.lower().endswith('.ini') or stem.lower().endswith('.py')) else (stem + '.ini')
            
            for f in list(os.listdir(gsx_dir)):
                if f in enable_bundle:
                    fp = os.path.join(gsx_dir, f)
                    if f.lower().endswith('.disabled'):
                        target_name = f[:-9]
                        target_fp = os.path.join(gsx_dir, target_name)
                        if os.path.exists(fp):
                            try: safe_rename_path(fp, target_fp)
                            except Exception: pass
                        if target_name.lower().endswith('.ini'):
                            target_ini_name = target_name
                    elif f.lower().endswith('.ini'):
                        target_ini_name = f

            target_icao = (icao or '').upper().strip()
            if target_icao:
                self.sync_airport_gsx_in_json(target_icao, True, target_ini_name, os.path.join(gsx_dir, target_ini_name))

            audit_data = audit_all_gsx_profiles(gsx_dir=gsx_dir)
            return json.dumps({"status": "ok", "data": audit_data}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)})

    def disable_gsx_profile(self, icao, filename):
        try:
            settings = get_settings()
            gsx_dir = settings.get("gsx_profile_path", get_default_gsx_path())
            if not gsx_dir or not os.path.exists(gsx_dir):
                return json.dumps({"status": "error", "message": "GSX directory not found."})

            if not filename or '..' in filename or '/' in filename or '\\' in filename:
                return json.dumps({"status": "error", "message": "Invalid filename."})

            target_icao = (icao or '').upper().strip()
            if not target_icao or len(target_icao) < 3:
                target_icao = extract_icao_from_gsx_filename(filename, file_path=os.path.join(gsx_dir, filename)) or ''

            disable_bundle = self._get_gsx_bundle_filenames(gsx_dir, target_icao, filename)
            for f in list(os.listdir(gsx_dir)):
                if f in disable_bundle:
                    fp = os.path.join(gsx_dir, f)
                    if os.path.exists(fp) and not f.lower().endswith('.disabled'):
                        dest_fp = fp + '.disabled'
                        try: safe_rename_path(fp, dest_fp)
                        except Exception: pass

            # Determine remaining active file for target_icao
            active_file = None
            has_profile = False
            if target_icao:
                for f in os.listdir(gsx_dir):
                    if f.lower() == 'configuration.ini' or f.lower().endswith('.disabled'):
                        continue
                    fp = os.path.join(gsx_dir, f)
                    f_icao = extract_icao_from_gsx_filename(f, valid_icaos={target_icao}, file_path=fp)
                    if f_icao == target_icao:
                        active_file = f
                        has_profile = True
                        break
                self.sync_airport_gsx_in_json(target_icao, has_profile, active_file, os.path.join(gsx_dir, active_file) if active_file else None)

            audit_data = audit_all_gsx_profiles(gsx_dir=gsx_dir)
            return json.dumps({"status": "ok", "data": audit_data}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)})

    def delete_gsx_profile(self, icao, filename):
        try:
            settings = get_settings()
            gsx_dir = settings.get("gsx_profile_path", get_default_gsx_path())
            if not gsx_dir or not os.path.exists(gsx_dir):
                return json.dumps({"status": "error", "message": "GSX directory not found."})

            if not filename or '..' in filename or '/' in filename or '\\' in filename:
                return json.dumps({"status": "error", "message": "Invalid filename."})

            target_icao = (icao or '').upper().strip()
            if not target_icao or len(target_icao) < 3:
                target_icao = extract_icao_from_gsx_filename(filename, file_path=os.path.join(gsx_dir, filename)) or ''

            delete_bundle = self._get_gsx_bundle_filenames(gsx_dir, target_icao, filename)
            deleted_any = False
            for f in list(os.listdir(gsx_dir)):
                if f in delete_bundle:
                    fp = os.path.join(gsx_dir, f)
                    if os.path.exists(fp) and os.path.isfile(fp):
                        try:
                            os.remove(fp)
                            deleted_any = True
                        except Exception: pass
            if not deleted_any:
                return json.dumps({"status": "error", "message": f"File '{filename}' not found."})

            # Determine remaining active file for target_icao
            active_file = None
            has_profile = False
            if target_icao:
                for f in os.listdir(gsx_dir):
                    if f.lower() == 'configuration.ini' or f.lower().endswith('.disabled'):
                        continue
                    fp = os.path.join(gsx_dir, f)
                    f_icao = extract_icao_from_gsx_filename(f, valid_icaos={target_icao}, file_path=fp)
                    if f_icao == target_icao:
                        active_file = f
                        has_profile = True
                        break
                self.sync_airport_gsx_in_json(target_icao, has_profile, active_file, os.path.join(gsx_dir, active_file) if active_file else None)

            audit_data = audit_all_gsx_profiles(gsx_dir=gsx_dir)
            return json.dumps({"status": "ok", "data": audit_data}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)})

    def delete_all_disabled_gsx_profiles(self):
        try:
            settings = get_settings()
            gsx_dir = settings.get("gsx_profile_path", get_default_gsx_path())
            if not gsx_dir or not os.path.exists(gsx_dir):
                return json.dumps({"status": "error", "message": "GSX directory not found."})

            deleted_count = 0
            for f in os.listdir(gsx_dir):
                if f.lower().endswith('.disabled'):
                    fp = os.path.join(gsx_dir, f)
                    try:
                        if os.path.isfile(fp):
                            os.remove(fp)
                            deleted_count += 1
                    except Exception as e:
                        print(f"Error removing {fp}: {e}")

            audit_data = audit_all_gsx_profiles(gsx_dir=gsx_dir)
            for a_icao, entry in audit_data.get('by_icao', {}).items():
                act_f = next((f['filename'] for f in entry.get('files', []) if not f.get('is_disabled')), None)
                self.sync_airport_gsx_in_json(a_icao, bool(act_f), act_f, os.path.join(gsx_dir, act_f) if act_f else None)

            return json.dumps({"status": "ok", "deleted_count": deleted_count, "data": audit_data}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)})

    def search_gsx_profile(self, icao, name="", extra_terms=""):
        import webbrowser
        import urllib.parse
        target_icao = (icao or '').upper().strip()
        url = f"https://flightsim.to/miscellaneous/gsx-pro?q={urllib.parse.quote(target_icao)}"
        webbrowser.open(url)
        return json.dumps({"status": "ok", "url": url})

    def reveal_file_in_explorer(self, file_path):
        import subprocess
        try:
            settings = get_settings()
            gsx_dir = settings.get("gsx_profile_path", get_default_gsx_path())
            full_path = file_path or ''
            if not os.path.isabs(full_path) and gsx_dir:
                full_path = os.path.join(gsx_dir, file_path)
            
            if os.path.exists(full_path):
                subprocess.Popen(f'explorer /select,"{os.path.normpath(full_path)}"')
                return json.dumps({"status": "ok"})
            elif gsx_dir and os.path.exists(gsx_dir):
                subprocess.Popen(f'explorer "{os.path.normpath(gsx_dir)}"')
                return json.dumps({"status": "ok"})
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)})
        return json.dumps({"status": "error", "message": "File not found"})

    def open_file_in_explorer(self, file_path):
        return self.reveal_file_in_explorer(file_path)

    def check_update(self, icao, name, vendor, version, pricing_type=""):
        import webbrowser
        import urllib.parse
        
        PAYWARE_VENDOR_URLS = {
            'orbx': 'https://orbxdirect.com/search?q={query}',
            'aerosoft': 'https://www.aerosoft.com/en/search?sSearch={query}',
            'inibuilds': 'https://inibuilds.com/search?q={query}',
            'flightbeam': 'https://www.flightbeam.com/search?q={query}',
            'flytampa': 'https://www.flytampa.org/',
            'pyreegue': 'https://contrail.shop/collections/pyreegue-dev-co',
            'fsdreamteam': 'https://www.fsdreamteam.com/',
            'fsdt': 'https://www.fsdreamteam.com/',
            'mk-studios': 'https://mkstudios.com/',
            'mk studios': 'https://mkstudios.com/',
            'drzewiecki': 'https://www.drzewiecki-design.net/products.htm',
            'drzewiecki design': 'https://www.drzewiecki-design.net/products.htm',
            'simmarket': 'https://secure.simmarket.com/advanced_search_result.php?keywords={query}',
            'simwings': 'https://www.aerosoft.com/en/search?sSearch={query}',
            'sim-wings': 'https://www.aerosoft.com/en/search?sSearch={query}',
            'digital design': 'https://secure.simmarket.com/advanced_search_result.php?keywords={query}',
            'nza': 'https://nzasimulations.com/',
            'nza simulations': 'https://nzasimulations.com/',
            'verticalsim': 'https://verticalsims.com/shop/',
            'latinvfr': 'https://www.latinvfr.com/',
            'pilotplus': 'https://pilotplus.io/',
            'threshold': 'https://www.thresholdx.net/search?q={query}',
            'tailstrike': 'https://secure.simmarket.com/advanced_search_result.php?keywords={query}',
            'gaya': 'https://www.gaya-studios.com/',
            'gaya simulations': 'https://www.gaya-studios.com/',
            'dominicdesignteam': 'https://secure.simmarket.com/advanced_search_result.php?keywords={query}',
            'taimedia': 'https://secure.simmarket.com/advanced_search_result.php?keywords={query}',
            'contrail': 'https://contrail.shop/search?q={query}',
            'macco': 'https://contrail.shop/search?q={query}',
            'bmworld': 'https://contrail.shop/search?q={query}',
            'amsim': 'https://contrail.shop/search?q={query}',
            'fly2high': 'https://contrail.shop/search?q={query}',
            'northern sky': 'https://contrail.shop/search?q={query}',
            'uk2000': 'https://www.uk2000scenery.com/'
        }

        clean_name = (name or '').strip()
        q_str = f"{icao} {clean_name}".strip() if clean_name and clean_name.lower() not in ['unknown', 'default'] else f"{icao}".strip()
        q_enc = urllib.parse.quote(q_str)

        v_lower = (vendor or '').lower().strip()
        target_url = None

        for key, pattern in PAYWARE_VENDOR_URLS.items():
            if key in v_lower:
                target_url = pattern.format(query=q_enc) if '{query}' in pattern else pattern
                break

        if not target_url:
            if pricing_type == 'Payware' or (vendor and vendor.lower() not in ['unknown', 'microsoft / asobo', 'asobo', 'unknown vendor']):
                target_url = f"https://secure.simmarket.com/advanced_search_result.php?keywords={q_enc}"
            else:
                target_url = f"https://flightsim.to/search?q={q_enc}&cat=airports%2Cscenery&exclude_cat=static-aircraft%2Cgsx-pro&sim=msfs2020%2Cmsfs2024"

        webbrowser.open(target_url)
        return json.dumps({"status": "ok", "url": target_url})

    def reveal_in_explorer(self, file_path):
        import subprocess
        try:
            if file_path and os.path.exists(file_path):
                subprocess.Popen(['explorer.exe', f'/select,"{os.path.abspath(file_path)}"'])
                return json.dumps({"status": "ok"})
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)})
        return json.dumps({"status": "error", "message": "File not found"})

    def set_user_category_override(self, icao, category):
        try:
            updated_ap, airports, auto_switched = apply_user_scenery_audit_override(
                icao, category=category, price_eur="__UNCHANGED__"
            )
            global AIRPORTS_CACHE
            AIRPORTS_CACHE = airports
            Api._invalidate_scenery_caches()
            return json.dumps({
                "status": "ok",
                "updated_airport": updated_ap,
                "auto_switched_payware": bool(auto_switched),
                "airports": airports
            }, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)})

    def update_scenery_audit_item(self, icao, category=None, price_val="__UNCHANGED__"):
        """
        Ultra-fast (<15ms) lightweight IPC update for manual Payware/Freeware toggles
        and inline price edits (in Airport Details or Scenery Audit Modal).
        Returns only `updated_airport` to avoid serializing 19,000+ airports on every click.
        """
        try:
            p_arg = "__UNCHANGED__"
            if price_val != "__UNCHANGED__":
                p_arg = float(price_val) if price_val is not None and str(price_val).strip() != '' else None
            updated_ap, airports, auto_switched = apply_user_scenery_audit_override(
                icao, category=category, price_eur=p_arg
            )
            global AIRPORTS_CACHE
            AIRPORTS_CACHE = airports
            Api._invalidate_scenery_caches()
            return json.dumps({
                "status": "ok",
                "updated_airport": updated_ap,
                "auto_switched_payware": bool(auto_switched)
            }, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)})

    def is_disclaimer_accepted(self):
        try:
            settings = get_settings()
            return json.dumps({"accepted": bool(settings.get("disclaimer_accepted", False))})
        except Exception as e:
            return json.dumps({"accepted": False})

    def accept_disclaimer(self):
        try:
            settings = get_settings()
            settings["disclaimer_accepted"] = True
            save_settings(settings)
            return json.dumps({"status": "ok"})
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)})

    def is_onboarding_completed(self):
        try:
            settings = get_settings()
            return json.dumps({"completed": bool(settings.get("has_seen_onboarding", False))})
        except Exception as e:
            return json.dumps({"completed": False})

    def set_onboarding_completed(self, completed=True):
        try:
            settings = get_settings()
            settings["has_seen_onboarding"] = bool(completed)
            save_settings(settings)
            return json.dumps({"status": "ok", "has_seen_onboarding": settings["has_seen_onboarding"]})
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)})

    def close_app(self):
        try:
            if hasattr(webview, 'windows') and webview.windows:
                webview.windows[0].destroy()
        except Exception as e:
            print("Error closing app:", e)
        return json.dumps({"status": "ok"})

    def get_exports_dir(self):
        """
        Returns a safe user-writable default directory (Documents or Downloads, falling back
        to %APPDATA%/SceneryX/exports). NEVER touches sys.executable, __file__, or Program Files.
        """
        home_dir = os.path.expanduser("~")
        candidates = []
        try:
            import ctypes.wintypes
            buf = ctypes.create_unicode_buffer(ctypes.wintypes.MAX_PATH)
            # CSIDL_PERSONAL = 5 (User's real Documents folder, including OneDrive redirection)
            if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0 and buf.value:
                candidates.append(buf.value)
        except Exception:
            pass
        if home_dir:
            candidates.append(os.path.join(home_dir, "Documents"))
            candidates.append(os.path.join(home_dir, "Downloads"))
        for cand in candidates:
            if cand and os.path.isdir(cand):
                return cand
        fallback_dir = os.path.join(USER_DATA_DIR, "exports")
        os.makedirs(fallback_dir, exist_ok=True)
        return fallback_dir

    def _get_fallback_export_file_path(self, default_filename):
        base_dir = os.path.join(self.get_exports_dir(), "SceneryX Exports")
        try:
            os.makedirs(base_dir, exist_ok=True)
        except Exception:
            base_dir = os.path.join(USER_DATA_DIR, "exports")
            os.makedirs(base_dir, exist_ok=True)
        return os.path.join(base_dir, default_filename)

    def export_collection_csv(self, airports_json_str):
        import csv
        try:
            airports = json.loads(airports_json_str)
            exports_dir = self.get_exports_dir()
            default_fname = f"SceneryX_Collection_{datetime.now().strftime('%Y-%m-%d')}.csv"
            file_path = None
            try:
                window = webview.windows[0] if getattr(webview, 'windows', None) else None
                if window is not None:
                    result = window.create_file_dialog(
                        webview.SAVE_DIALOG,
                        directory=exports_dir,
                        save_filename=default_fname,
                        file_types=('CSV Files (*.csv)', 'All files (*.*)')
                    )
                    if not result:
                        return json.dumps({"status": "cancelled"})
                    file_path = result[0] if isinstance(result, (list, tuple)) else result
                else:
                    file_path = self._get_fallback_export_file_path(default_fname)
            except Exception:
                file_path = self._get_fallback_export_file_path(default_fname)

            if not str(file_path).lower().endswith('.csv'):
                file_path = f"{file_path}.csv"

            os.makedirs(os.path.dirname(os.path.abspath(file_path)), exist_ok=True)
            with open(file_path, 'w', newline='', encoding='utf-8-sig') as f:
                writer = csv.writer(f)
                writer.writerow([
                    'ICAO', 'Name', 'City', 'Country', 'Pricing Model',
                    'Vendor/Developer', 'Manifest Creator', 'Version', 'Package Name', 'Disk Size',
                    'GSX Profile', 'GSX INI File', 'Price (EUR)', 'User Rating'
                ])
                for ap in airports:
                    writer.writerow([
                        ap.get('icao', ''),
                        ap.get('name', ''),
                        ap.get('city', ''),
                        ap.get('country', ''),
                        ap.get('pricing_type', ''),
                        ap.get('vendor', ''),
                        ap.get('manifest_creator', ''),
                        ap.get('version', ''),
                        ap.get('package_name', ''),
                        ap.get('size_str', ''),
                        'Yes' if ap.get('has_gsx_profile') else 'No',
                        ap.get('gsx_profile_filename', ''),
                        ap.get('price_eur', 0.0),
                        ap.get('rating', 0.0)
                    ])
            return json.dumps({"status": "ok", "path": file_path, "count": len(airports)}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)})

    def check_payware_stores(self, icao, airport_name=""):
        """Check availability of payware scenery for an ICAO code across major stores."""
        import urllib.request
        import urllib.parse
        import json
        import re
        from concurrent.futures import ThreadPoolExecutor

        if not hasattr(self, '_payware_store_cache'):
            self._payware_store_cache = {}

        icao_clean = (icao or "").strip().upper()
        name_clean = (airport_name or "").strip()
        if not icao_clean:
            return json.dumps([])

        cache_key = f"{icao_clean}_{name_clean.lower()}"
        cached = self._payware_store_cache.get(cache_key)
        if cached and (time.time() - cached[0]) < cached[1]:
            return json.dumps(cached[2])

        import threading as _thr
        _fetch_state = _thr.local()  # per store worker: did a network request fail?

        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
        }

        def fetch_html(u, post_json=None):
            try:
                h = dict(headers)
                data = None
                if post_json is not None:
                    h['Content-Type'] = 'application/json'
                    h['Origin'] = 'https://orbxdirect.com'
                    h['Referer'] = 'https://orbxdirect.com/'
                    data = json.dumps(post_json).encode('utf-8')
                req = urllib.request.Request(u, data=data, headers=h)
                with urllib.request.urlopen(req, timeout=5) as resp:
                    return resp.read().decode('utf-8', errors='ignore')
            except Exception:
                # Remember the failure: "store unreachable" must not be shown as "not sold there".
                _fetch_state.failed = True
                return ''

        BLACKLIST_KEYWORDS = [
            '1935', '1940', '1944', '1945', '1950', '1960', '1970', '1980',
            'retro', 'vintage', 'historical', 'historic', 'mesh', 'dem', 'traffic',
            'sound', 'pushback', 'ground service', 'gsx', 'livery', 'liveries',
            'texture', 'textures', 'night lighting', 'night light', 'lighting',
            'trial', 'free trial', 'emergencydispatcher', 'donation', 'linienstern',
            'skyelite', 'landmark', 'landmarks', 'city pack', 'city scenery', 'bridges',
            'photogrammetry', 'satellite', 'aerial', 'poi', 'points of interest',
            'profile', 'profiles', 'approach plate', 'charts', 'guide', 'manual',
            'tree', 'trees', 'vegetation', 'foliage', 'forest'
        ]

        clean_words = []
        if name_clean:
            for w in re.split(r'[\s\-,/]+', name_clean):
                w_clean = re.sub(r'[^a-zA-Z]', '', w).strip()
                if len(w_clean) >= 4 and w_clean.lower() not in ['airport', 'international', 'regional', 'national', 'field', 'paris', 'london', 'berlin', 'town', 'city', 'east', 'west', 'north', 'south']:
                    clean_words.append(w_clean.lower())

        def check_sm(code):
            u = f"https://secure.simmarket.com/advanced_search_result.php?keywords={code}"
            h = fetch_html(u)
            if not h or "There is no product that matches the search criteria" in h:
                return False, u, None, "", ""
            cards = re.findall(r'<a[^>]*class=[\'"]product-card__name[\'"][^>]*href=([^\s>]+)[^>]*>([\s\S]*?)</a>([\s\S]*?)product-card__price[\s\S]*?<span>([\s\S]*?)</span>', h)
            for link, title, middle, price_raw in cards:
                t = re.sub(r'<[^>]+>', '', title).strip()
                t_low = t.lower()
                # 1. Blacklist check (landmarks, retro, sounds, etc.)
                if any(b in t_low for b in BLACKLIST_KEYWORDS):
                    continue
                # 2. Simulator check (exclude X-Plane, P3D, FSX if not MSFS)
                if any(old in t_low for old in ['p3d', 'prepar3d', 'fsx', 'fs9', 'xp11', 'xp12', 'xp ', 'x-plane', 'xplane']) and 'msfs' not in t_low:
                    continue
                # 3. Product title must explicitly match ICAO code or airport city name
                has_code = bool(re.search(r'\b' + re.escape(code.lower()) + r'\b', t_low))
                has_name = any(re.search(r'\b' + re.escape(cw) + r'\b', t_low) for cw in clean_words) if clean_words else False
                if not (has_code or has_name):
                    continue

                p_clean = re.sub(r'<[^>]+>', '', price_raw).replace('&nbsp;', ' ').strip()
                num_m = re.search(r'(\d+[\.,]\d{2})', p_clean)
                price_val = float(num_m.group(1).replace(',', '.')) if num_m else None
                clean_link = link.strip('\'"')
                if clean_link.startswith('//'): clean_link = 'https:' + clean_link
                elif not clean_link.startswith('http'): clean_link = 'https://secure.simmarket.com/' + clean_link.lstrip('/')

                dev_m = re.search(r'class=[\'"]product-card__manufacturer-name[\'"][^>]*>([\s\S]*?)</a>', middle)
                dev_name = re.sub(r'<[^>]+>', '', dev_m.group(1)).strip() if dev_m else ""

                return True, clean_link, price_val, "EUR", dev_name
            return False, u, None, "", ""

        def check_orbx(code):
            default_u = f"https://orbxdirect.com/?s={code}"
            res = fetch_html("https://orbxdirect.com/api/v4/search", post_json={"search": code})
            if not res:
                return False, default_u, None, "", ""
            try:
                d = json.loads(res)
                results = d.get('data', {}).get('results', [])
                for p in results:
                    slug = p.get('slug', '')
                    name = p.get('primary_text', '')
                    full_desc = (slug + ' ' + name).lower()
                    if any(b in full_desc for b in BLACKLIST_KEYWORDS):
                        continue
                    if any(old in full_desc for old in ['p3d', 'prepar3d', 'fsx', 'fs9', 'xp11', 'xp12', 'xp ', 'x-plane', 'xplane']) and 'msfs' not in full_desc:
                        continue
                    if re.search(r'(^|-)' + re.escape(code.lower()) + r'(-|$)', slug) or code.lower() in slug:
                        prod_url = f"https://orbxdirect.com/product/{slug}"
                        pricing = p.get('pricing') or {}
                        price_val = pricing.get('price') or pricing.get('base')
                        price_float = float(price_val) if price_val is not None else None
                        comp = p.get('company')
                        dev_name = comp.get('name') if isinstance(comp, dict) else (comp if isinstance(comp, str) else "")
                        return True, prod_url, price_float, "AUD", dev_name
            except Exception:
                pass
            return False, default_u, None, "", ""

        def check_ini(code):
            u = f"https://inibuilds.com/search?q={code}&options%5Bprefix%5D=last"
            h = fetch_html(u)
            if not h or "0 results" in h.lower() or "could not find any results" in h.lower():
                return False, u, None, "", ""
            cards = re.findall(r'class=[\'"][^\'"]*card__heading[^\'"]*[\'"][\s\S]*?<a\s+href=[\'"]([^\'"]*)[\'"][^>]*>([\s\S]*?)</a>([\s\S]*?)(?=class=[\'"][^\'"]*card__heading|class=[\'"][^\'"]*footer|$)', h)
            for link, title, card_body in cards:
                t = re.sub(r'<[^>]+>', '', title).strip()
                t_low = t.lower()
                if any(b in t_low for b in BLACKLIST_KEYWORDS):
                    continue
                if re.search(r'\b' + re.escape(code) + r'\b', t, re.IGNORECASE):
                    prod_url = f"https://inibuilds.com{link}" if link.startswith('/') else f"https://inibuilds.com/{link}"
                    price_val, curr = None, "GBP"
                    dev_name = ""
                    idx = h.find(link)
                    if idx != -1:
                        snippet = h[idx:idx+4500]
                        m = re.search(r'class=[\'"]?money[\'"]?[^>]*>[^\d]*(\d+[\.,]\d{2})\s*([A-Z]{3})', snippet)
                        if not m:
                            m = re.search(r'[Â£$â‚¬]\s*(\d+[\.,]\d{2})\s*([A-Z]{3})?', snippet)
                        if m:
                            price_val = float(m.group(1).replace(',', '.'))
                            if len(m.groups()) > 1 and m.group(2):
                                curr = m.group(2)
                        dev_m = re.search(r'vendorColor[^>]*>([\s\S]*?)</div>', snippet)
                        if dev_m:
                            raw_vendor = re.sub(r'<[^>]+>', '', dev_m.group(1)).strip()
                            if raw_vendor.lower() in ['inibuilds', 'iniscene']:
                                if any(k in t_low for k in [' x ', 'collab', 'collaboration', '/']):
                                    dev_name = raw_vendor
                                else:
                                    dev_name = ""
                            else:
                                dev_name = raw_vendor
                    return True, prod_url, price_val, curr, dev_name
            return False, u, None, "", ""

        def get_fsto_prices():
            if not hasattr(self, '_fsto_prices_cache'):
                self._fsto_prices_cache = {}
            if self._fsto_prices_cache:
                return self._fsto_prices_cache
            try:
                p_req = urllib.request.Request('https://flightsim.to/backend/store/prices', headers={'User-Agent': 'Mozilla/5.0', 'Referer': 'https://flightsim.to/store/'})
                with urllib.request.urlopen(p_req, timeout=4) as p_resp:
                    self._fsto_prices_cache = json.loads(p_resp.read().decode('utf-8'))
            except Exception:
                pass
            return self._fsto_prices_cache

        def check_fsto(code):
            default_u = f"https://flightsim.to/store/search?q={code}"
            code_low = code.lower()

            candidates = []
            queries = [code]
            if name_clean and len(name_clean) >= 4:
                queries.append(name_clean)
            elif len(clean_words) == 1:
                queries.append(clean_words[0])

            for q in queries:
                u = f"https://flightsim.to/backend/store/search?query={urllib.parse.quote(q)}"
                try:
                    req = urllib.request.Request(u, headers={'User-Agent': 'Mozilla/5.0', 'Referer': 'https://flightsim.to/store/'})
                    with urllib.request.urlopen(req, timeout=4) as resp:
                        d = json.loads(resp.read().decode('utf-8'))
                        for it in d.get('data', []):
                            if it.get('id') not in [c.get('id') for c in candidates]:
                                candidates.append(it)
                except Exception:
                    pass

            if not candidates:
                return False, default_u, None, "", ""

            prices = get_fsto_prices()

            def find_fsto_price(slug, code_val):
                if not prices or not slug:
                    return None
                if slug in prices:
                    return prices[slug]
                slug_tokens = set(re.split(r'[-_\s]+', slug.lower()))
                for k, v in prices.items():
                    k_tokens = set(re.split(r'[-_\s]+', k.lower()))
                    if slug_tokens == k_tokens:
                        return v
                code_low_val = code_val.lower()
                best_match = None
                best_score = 0
                for k, v in prices.items():
                    k_tokens = set(re.split(r'[-_\s]+', k.lower()))
                    if code_low_val in k_tokens:
                        overlap = len(slug_tokens & k_tokens)
                        if overlap > best_score:
                            best_score = overlap
                            best_match = v
                if best_match and best_score >= 3:
                    return best_match
                return None

            # Prioritize candidates that have an available price in prices map
            candidates.sort(key=lambda it: 0 if find_fsto_price(it.get('slug'), code) else 1)

            for it in candidates:
                title = it.get('title', '')
                t_low = title.lower()
                slug = it.get('slug', '')
                cat = it.get('category', '')

                # Exclude blacklisted items or non-airports
                if any(b in t_low for b in BLACKLIST_KEYWORDS) or any(b in slug for b in BLACKLIST_KEYWORDS):
                    continue
                if cat and cat not in ['Airports', 'Scenery', 'Scenery Enhancements']:
                    continue

                matched = False
                if re.search(r'\b' + re.escape(code_low) + r'\b', t_low) or re.search(r'(^|-)' + re.escape(code_low) + r'(-|$)', slug):
                    matched = True
                elif name_clean and len(name_clean) >= 4 and re.search(r'\b' + re.escape(name_clean.lower()) + r'\b', t_low):
                    matched = True
                elif len(clean_words) == 1:
                    cw = clean_words[0]
                    if len(cw) >= 4 and (re.search(r'\b' + re.escape(cw) + r'\b', t_low) or re.search(r'(^|-)' + re.escape(cw) + r'(-|$)', slug)):
                        matched = True
                elif len(clean_words) >= 2:
                    if all(re.search(r'\b' + re.escape(cw) + r'\b', t_low) or re.search(r'(^|-)' + re.escape(cw) + r'(-|$)', slug) for cw in clean_words[:2]):
                        matched = True

                if not matched:
                    continue

                price_val, curr = None, ""
                p_info = find_fsto_price(slug, code)
                if p_info:
                    raw_us = p_info.get('US', '')
                    raw_fr = p_info.get('FR', '')
                    if raw_us:
                        m_num = re.search(r'(\d+[\.,]\d{2})', raw_us)
                        if m_num:
                            price_val = float(m_num.group(1).replace(',', '.'))
                            curr = "USD"
                    elif raw_fr:
                        m_num = re.search(r'(\d+[\.,]\d{2})', raw_fr)
                        if m_num:
                            price_val = float(m_num.group(1).replace(',', '.'))
                            curr = "EUR"

                author = it.get('author', {}).get('name', '').strip()
                link = it.get('link') or f"https://flightsim.to/store/product/{slug}"
                return True, link, price_val, curr, author

            return False, default_u, None, "", ""

        def check_aero(code):
            default_url = f"https://www.aerosoft.com/en/search?sSearch={code}"
            h = fetch_html(default_url)
            if not h:
                return False, default_url, None, "", ""

            matches = re.findall(r'<a\s+href=[\'"]([^\'"]*)[\'"]\s+class=[\'"][^\'"]*product--title[^\'"]*[\'"]\s+title=[\'"]([^\'"]*)[\'"]', h)
            
            clean_words = []
            if name_clean:
                words = re.split(r'[\s\-,/]+', name_clean)
                for w in words:
                    w_clean = re.sub(r'[^a-zA-Z]', '', w).strip()
                    if len(w_clean) >= 4 and w_clean.lower() not in ['airport', 'international', 'regional', 'national', 'field']:
                        clean_words.append(w_clean.lower())

            for link, title in matches:
                t_low = title.lower()
                l_low = link.lower()
                code_low = code.lower()
                # 1. Blacklist check
                if any(b in t_low for b in BLACKLIST_KEYWORDS) or any(b in l_low for b in BLACKLIST_KEYWORDS):
                    continue
                # 2. Simulator check (exclude X-Plane, P3D, FSX if not MSFS)
                if any(old in t_low or old in l_low for old in ['p3d', 'prepar3d', 'fsx', 'fs9', 'xp11', 'xp12', 'xp ', 'x-plane', 'xplane']) and 'msfs' not in t_low and 'msfs' not in l_low:
                    continue
                    
                matched = False
                if re.search(r'\b' + re.escape(code_low) + r'\b', t_low) or re.search(r'(^|[/\-_])' + re.escape(code_low) + r'([/\-_]|$)', l_low):
                    matched = True
                elif clean_words:
                    for cw in clean_words:
                        if re.search(r'\b' + re.escape(cw) + r'\b', t_low) or re.search(r'(^|[/\-_])' + re.escape(cw) + r'([/\-_]|$)', l_low):
                            matched = True
                            break

                if matched:
                    idx = h.find(link)
                    price_val = None
                    if idx != -1:
                        snippet = h[idx:idx+1800]
                        p_m = re.search(r'price--default[^>]*>[\s\S]*?(\d+[\.,]\d{2})', snippet)
                        if p_m:
                            price_val = float(p_m.group(1).replace(',', '.'))

                    dev_name = ""
                    m_lead = re.match(r'^(sim-wings|fsdg|stairport sceneries|stairport|flightbeam|flytampa|mk-studios|mk studios|justsim|drzewiecki design|prealsoft)\b', title, re.IGNORECASE)
                    if m_lead:
                        dev_name = m_lead.group(1)

                    return True, link, price_val, "EUR", dev_name

            return False, default_url, None, "", ""

        # Developer Direct Store Catalogs
        DEV_CATALOGS = {
            'Flightbeam': {
                'KSFO': 'https://shop.flightbeam.net/products/flightbeam-ksfo-captains-edition-msfs',
                'KPHX': 'https://shop.flightbeam.net/products/flightbeam-kphx',
                'KDEN': 'https://shop.flightbeam.net/products/flightbeam-kden-msfs',
                'KIAD': 'https://shop.flightbeam.net/products/flightbeam-kiad-for-msfs',
                'KMSP': 'https://shop.flightbeam.net/products/flightbeam-kmsp-msfs',
                'LFBO': 'https://shop.flightbeam.net/products/flightbeam-lfbo-msfs',
                'LFBZ': 'https://shop.flightbeam.net/products/flightbeam-lfbz',
                'NZAA': 'https://shop.flightbeam.net/products/flightbeam-nzaa-msfs',
                'NZWN': 'https://shop.flightbeam.net/products/flightbeam-nzwn-msfs',
                'LSGG': 'https://shop.flightbeam.net/collections/frontpage/products/jetstream-lsgg-geneva-airport-for-microsoft-flight-simulator',
                'LFPO': 'https://shop.flightbeam.net/products/jetstream-designs-lfpo',
                'LFRS': 'https://shop.flightbeam.net/products/jetstream-designs-lfrs',
                'LIML': 'https://shop.flightbeam.net/products/jetstream-designs-liml'
            },
            'FlyTampa': {
                'EHAM': 'https://www.flytampa.org/eham.html',
                'KLAS': 'https://www.flytampa.org/klas.html',
                'YSSY': 'https://www.flytampa.org/yssy.html',
                'CYYZ': 'https://www.flytampa.org/cyyz.html',
                'CYUL': 'https://www.flytampa.org/cyul.html',
                'LGAV': 'https://www.flytampa.org/lgav.html',
                'LGKR': 'https://www.flytampa.org/lgkr.html',
                'LGIR': 'https://www.flytampa.org/lgir.html',
                'LGTS': 'https://www.flytampa.org/lgts.html',
                'VHHX': 'https://www.flytampa.org/vhhx.html',
                'TNCM': 'https://www.flytampa.org/tncm.html',
                'EGNJ': 'https://www.flytampa.org/egnj.html',
                'LOWW': 'https://www.flytampa.org/loww.html',
                'KBOS': 'https://www.flytampa.org/kbos.html',
                'EKCH': 'https://www.flytampa.org/ekch.html'
            },
            'FSDreamTeam': {
                'KORD': 'https://www.fsdreamteam.com/products_kordv2_msfs.html',
                'CYVR': 'https://www.fsdreamteam.com/products_cyvr2_msfs.html',
                'LFSB': 'https://www.fsdreamteam.com/products_lfsb.html',
                'LSZH': 'https://www.fsdreamteam.com/products_zurich_msfs.html',
                'KEYW': 'https://www.fsdreamteam.com/products_keyw_msfs.html',
                'KSDF': 'https://www.fsdreamteam.com/products_ksdf_msfs.html',
                'KIAH': 'https://www.fsdreamteam.com/products_kiah_msfs.html',
                'KCLT': 'https://www.fsdreamteam.com/products_kclt_msfs.html',
                'LFEQ': 'https://www.fsdreamteam.com/products_lfeq_msfs.html',
                'LFNC': 'https://www.fsdreamteam.com/products_lfnc_msfs.html'
            },
            'Jetstream Designs': {
                'LSGG': 'https://www.jetstream-designs.com/lsgg-for-msfs',
                'LFPO': 'https://www.jetstream-designs.com/lfpo-for-msfs',
                'LFRS': 'https://www.jetstream-designs.com/lfrs-for-msfs',
                'LIML': 'https://www.jetstream-designs.com/liml-for-msfs'
            },
            'NZA Simulations': {
                'NZQN': 'https://nzasimulations.com/',
                'NZNS': 'https://nzasimulations.com/',
                'NZCH': 'https://nzasimulations.com/',
                'YMHB': 'https://nzasimulations.com/',
                'NZMC': 'https://nzasimulations.com/',
                'NZFJ': 'https://nzasimulations.com/',
                'NZWF': 'https://nzasimulations.com/'
            },
            'Pyreegue Dev Co.': {
                'EGBB': 'https://contrail.shop/products/pyreegue-egbb-birmingham-msfs-2020-2024',
                'EGPH': 'https://contrail.shop/products/pyreegue-egph-edinburgh-airport-v2-msfs',
                'EGPF': 'https://contrail.shop/products/egpf-glasgow-airport-msfs',
                'EGAA': 'https://contrail.shop/products/egaa-belfast-airport-msfs',
                'EGNX': 'https://contrail.shop/products/egnx-east-midlands-airport-msfs',
                'LYTV': 'https://contrail.shop/products/lytv-tivat-airport-msfs',
                'UKOO': 'https://contrail.shop/products/ukoo-odesa-airport-msfs',
                'UKLL': 'https://contrail.shop/products/ukll-lviv-airport-msfs'
            },
            'Drzewiecki Design': {
                'EPWA': 'https://drzewiecki-design.net/products.htm',
                'EPKK': 'https://drzewiecki-design.net/products.htm',
                'EPGD': 'https://drzewiecki-design.net/products.htm',
                'EPPO': 'https://drzewiecki-design.net/products.htm',
                'EPRZ': 'https://drzewiecki-design.net/products.htm',
                'KDCA': 'https://drzewiecki-design.net/products.htm',
                'KEWR': 'https://drzewiecki-design.net/products.htm',
                'KMDW': 'https://drzewiecki-design.net/products.htm',
                'KRNT': 'https://drzewiecki-design.net/products.htm',
                'KBFI': 'https://drzewiecki-design.net/products.htm',
                'KPAE': 'https://drzewiecki-design.net/products.htm'
            },
            'LatinVFR': {
                'KMIA': 'https://latinvfr.com/products/latinvfr-miami-kmia-msfs',
                'KFLL': 'https://latinvfr.com/products/fort-lauderdale-hollywood-intl-kfll-for-msfs',
                'LEBL': 'https://latinvfr.com/products/lvfr-barcelona-lebl-for-msfs',
                'LEMD': 'https://latinvfr.com/products/madrid-barajas-airport-lemd-and-city-for-msfs',
                'KMSY': 'https://latinvfr.com/products/new-orleans-international-airport-kmsy-for-msfs',
                'KBDL': 'https://latinvfr.com/products/latinvfr-bradley-kbdl-msfs',
                'KSAN': 'https://latinvfr.com/products/latinvfr-san-diego-intl-airport-ksan-msfs',
                'KBWI': 'https://latinvfr.com/products/baltimore-washington-kbwi-for-msfs',
                'KLSV': 'https://latinvfr.com/products/copy-of-madrid-barajas-airport-lemd-and-city-for-msfs',
                'KNKX': 'https://latinvfr.com/products/copy-of-fort-lauderdale-hollywood-intl-kfll-for-msfs',
                'SCEL': 'https://latinvfr.com/products/santiago-chile-scel-for-msfs',
                'TJSJ': 'https://latinvfr.com/products/san-juan-tjsj-for-msfs'
            }
        }

        PYREEGUE_PRICES = {
            'EGBB': (23.68, 'EUR'),
            'EGPH': (23.68, 'EUR'),
            'EGPF': (15.39, 'EUR'),
            'EGAA': (18.94, 'EUR'),
            'EGNX': (18.94, 'EUR'),
            'LYTV': (5.91, 'EUR'),
            'UKOO': (9.47, 'EUR'),
            'UKLL': (9.47, 'EUR')
        }

        LATINVFR_PRICES = {
            'KMIA': 8.99,
            'KFLL': 8.99,
            'LEBL': 8.99,
            'LEMD': 12.99,
            'KMSY': 12.49,
            'KBDL': 7.99,
            'KSAN': 7.99,
            'KBWI': 8.99,
            'KLSV': 5.99,
            'KNKX': 5.99,
            'SCEL': 8.99,
            'TJSJ': 8.99
        }

        def check_pyreegue(code):
            prod_url = DEV_CATALOGS['Pyreegue Dev Co.'].get(code)
            if prod_url:
                p_info = PYREEGUE_PRICES.get(code, (18.99, "EUR"))
                return True, prod_url, p_info[0], p_info[1], "Pyreegue Dev Co."
            return False, "https://contrail.shop/collections/pyreegue-dev-co", None, "", ""

        def check_latinvfr(code):
            prod_url = DEV_CATALOGS['LatinVFR'].get(code)
            if prod_url:
                price = LATINVFR_PRICES.get(code, 12.99)
                return True, prod_url, price, "USD", "LatinVFR"
            return False, f"https://latinvfr.com/search?q={code}", None, "", ""

        def check_flightbeam(code):
            prod_url = DEV_CATALOGS['Flightbeam'].get(code)
            if not prod_url:
                return False, f"https://shop.flightbeam.net/search?q={code}", None, "", ""
            dev_name = "Jetstream Designs" if 'jetstream' in prod_url.lower() else "Flightbeam Studios"
            try:
                req = urllib.request.Request(prod_url, headers={'User-Agent': 'Mozilla/5.0', 'Accept-Language': 'fr-FR,fr;q=0.9'})
                with urllib.request.urlopen(req, timeout=4) as resp:
                    html = resp.read().decode('utf-8', errors='ignore')
                    num_m = re.search(r'â‚¬\s*(\d+[\.,]\d{2})|(\d+[\.,]\d{2})\s*â‚¬', html)
                    if num_m:
                        val = num_m.group(1) or num_m.group(2)
                        return True, prod_url, float(val.replace(',', '.')), "EUR", dev_name
                    usd_m = re.search(r'\$\s*(\d+[\.,]\d{2})', html)
                    if usd_m:
                        return True, prod_url, float(usd_m.group(1).replace(',', '.')), "USD", dev_name
            except Exception as _sx_err:
                sx_log.swallowed("main.check_flightbeam", _sx_err)
            try:
                json_u = prod_url.split('?')[0] + '.json'
                req = urllib.request.Request(json_u, headers={'User-Agent': 'Mozilla/5.0'})
                with urllib.request.urlopen(req, timeout=4) as resp:
                    d = json.loads(resp.read().decode('utf-8'))
                    v = d.get('product', {}).get('variants', [{}])[0]
                    if v.get('price'):
                        return True, prod_url, float(v['price']), "USD", dev_name
            except Exception:
                pass
            return True, prod_url, None, "", dev_name

        def check_francevfr(code):
            u = f"https://www.vfrnetwork.com/shop/fr/recherche?controller=search&s={code}"
            h = fetch_html(u)
            if not h or 'product-miniature' not in h:
                return False, u, None, "", ""
            articles = re.findall(r'<article[^>]*class=[\'"][^\'"]*product-miniature[\s\S]*?</article>', h)
            for art in articles:
                t_m = re.search(r'product-title[\s\S]*?<a[^>]*>([\s\S]*?)</a>', art)
                title = re.sub(r'<[^>]+>', '', t_m.group(1)).strip() if t_m else ""
                if any(b_kw in title.lower() for b_kw in BLACKLIST_KEYWORDS):
                    continue
                if re.search(r'\b' + re.escape(code) + r'\b', title, re.IGNORECASE):
                    p_m = re.search(r'<span[^>]*class=[\'"][^\'"]*price[^\'"]*[\'"][^>]*>([\s\S]*?)</div>', art)
                    price_val = None
                    if p_m:
                        raw_p = re.sub(r'<[^>]+>', '', p_m.group(1)).replace('\xa0', ' ').strip()
                        num_m = re.search(r'(\d+[\.,]\d{2})', raw_p)
                        if num_m:
                            price_val = float(num_m.group(1).replace(',', '.'))
                    return True, u, price_val, "EUR", "France VFR"
            return False, u, None, "", ""

        def check_contrail(code):
            u = f"https://contrail.shop/search/suggest.json?q={code}&resources[type]=product"
            fallback_u = f"https://contrail.shop/search?q={code}"
            try:
                req = urllib.request.Request(u, headers={'User-Agent': 'Mozilla/5.0'})
                with urllib.request.urlopen(req, timeout=5) as resp:
                    data = json.loads(resp.read().decode('utf-8'))
                    products = data.get('resources', {}).get('results', {}).get('products', [])
                    for p in products:
                        title = p.get('title', '')
                        handle = p.get('handle', '')
                        if re.search(r'\b' + re.escape(code) + r'\b', title, re.IGNORECASE) or re.search(r'\b' + re.escape(code) + r'\b', handle, re.IGNORECASE):
                            price = float(p.get('price')) if p.get('price') else None
                            prod_url = f"https://contrail.shop/products/{handle}"
                            dev_name = p.get('vendor') or ""
                            return True, prod_url, price, "EUR", dev_name
            except Exception:
                pass
            return False, fallback_u, None, "", ""

        stores_def = [
            ("France VFR", check_francevfr, "", "dev"),
            ("Flightbeam Studios", check_flightbeam, "", "dev"),
            ("FlyTampa", lambda c: (c in DEV_CATALOGS['FlyTampa'], DEV_CATALOGS['FlyTampa'].get(c, "https://www.flytampa.org/"), 21.99, "USD", "FlyTampa"), "", "dev"),
            ("FSDreamTeam", lambda c: (c in DEV_CATALOGS['FSDreamTeam'], DEV_CATALOGS['FSDreamTeam'].get(c, "https://www.fsdreamteam.com/products_msfs.html"), 19.99, "USD", "FSDreamTeam"), "", "dev"),
            ("Jetstream Designs", lambda c: (c in DEV_CATALOGS['Jetstream Designs'], DEV_CATALOGS['Jetstream Designs'].get(c, "https://www.jetstream-designs.com/"), None, "", "Jetstream Designs"), "", "dev"),
            ("NZA Simulations", lambda c: (c in DEV_CATALOGS['NZA Simulations'], DEV_CATALOGS['NZA Simulations'].get(c, "https://nzasimulations.com/"), 24.99, "AUD", "NZA Simulations"), "", "dev"),
            ("Pyreegue Dev Co.", check_pyreegue, "", "dev"),
            ("Drzewiecki Design", lambda c: (c in DEV_CATALOGS['Drzewiecki Design'], DEV_CATALOGS['Drzewiecki Design'].get(c, "https://drzewiecki-design.net/products.htm"), 21.00, "EUR", "Drzewiecki Design"), "", "dev"),
            ("LatinVFR", check_latinvfr, "", "dev"),
            ("simMarket", check_sm, "", "market"),
            ("Orbx Direct", check_orbx, "", "market"),
            ("Flightsim.to Store", check_fsto, "", "market"),
            ("iniBuilds Store", check_ini, "", "market"),
            ("Aerosoft Shop", check_aero, "", "market"),
            ("Contrail Web Shop", check_contrail, "", "market")
        ]

        def _run_store(fn, code):
            _fetch_state.failed = False
            try:
                return fn(code), bool(getattr(_fetch_state, "failed", False))
            except Exception:
                return (False, "", None, "", ""), True

        results = []
        with ThreadPoolExecutor(max_workers=8) as ex:
            futures = {ex.submit(_run_store, fn, icao_clean): (name, desc, st_type) for name, fn, desc, st_type in stores_def}
            for fut in futures:
                name, desc, st_type = futures[fut]
                unreachable = False
                try:
                    res, unreachable = fut.result()
                    found = res[0]
                    final_url = res[1]
                    price = res[2] if len(res) > 2 else None
                    curr = res[3] if len(res) > 3 else ""
                    developer = res[4] if len(res) > 4 else ""
                except Exception:
                    found, final_url, price, curr, developer = False, "", None, "", ""
                    unreachable = True
                results.append({
                    "name": name,
                    "url": final_url,
                    "desc": desc,
                    "found": found,
                    "unreachable": bool(unreachable and not found),
                    "type": st_type,
                    "price": price,
                    "currency": curr,
                    "developer": developer
                })

        # Order: dev stores with found=True first, then available market stores, then unavailable market stores
        def sort_key(x):
            is_found = 0 if x.get("found") else 1
            is_dev = 0 if x.get("type") == "dev" else 1
            return (is_found, is_dev)

        results.sort(key=sort_key)

        # Cache for 6 h; only 10 min when a store could not be reached, so it is retried soon.
        ttl = 600 if any(r.get("unreachable") for r in results) else 6 * 3600
        self._payware_store_cache[cache_key] = (time.time(), ttl, results)
        return json.dumps(results)

    def export_collection_json(self, airports_json_str):
        try:
            airports = json.loads(airports_json_str)
            exports_dir = self.get_exports_dir()
            default_fname = f"SceneryX_Backup_{datetime.now().strftime('%Y-%m-%d')}.json"
            file_path = None
            try:
                window = webview.windows[0] if getattr(webview, 'windows', None) else None
                if window is not None:
                    result = window.create_file_dialog(
                        webview.SAVE_DIALOG,
                        directory=exports_dir,
                        save_filename=default_fname,
                        file_types=('JSON Files (*.json)', 'All files (*.*)')
                    )
                    if not result:
                        return json.dumps({"status": "cancelled"})
                    file_path = result[0] if isinstance(result, (list, tuple)) else result
                else:
                    file_path = self._get_fallback_export_file_path(default_fname)
            except Exception:
                file_path = self._get_fallback_export_file_path(default_fname)

            if not str(file_path).lower().endswith('.json'):
                file_path = f"{file_path}.json"

            os.makedirs(os.path.dirname(os.path.abspath(file_path)), exist_ok=True)
            with open(file_path, 'w', encoding='utf-8') as f:
                json.dump(airports, f, indent=2, ensure_ascii=False)

            return json.dumps({"status": "ok", "path": file_path, "count": len(airports)}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)})

    # =========================================================================
    # SUITE PERFORMANCE : FLIGHT RIG OPTIMIZER & LIVE BLACKBOX TELEMETRY
    # =========================================================================

    def get_rig_diagnostics(self, flight_profile='LINER', vr_refresh_rate=72, preferred_display_id=None, profile_id=None, target_mode=None):
        try:
            data = flight_rig_optimizer.get_full_rig_diagnostics(
                flight_profile=flight_profile,
                vr_refresh_rate=vr_refresh_rate,
                preferred_display_id=preferred_display_id,
                profile_id=profile_id,
                target_mode=target_mode,
            )
            return json.dumps(data, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"error": str(e)}, ensure_ascii=False)

    def calculate_rig_profile(self, user_specs_json):
        try:
            specs = json.loads(user_specs_json) if isinstance(user_specs_json, str) else user_specs_json
            profile = flight_rig_optimizer.generate_optimized_rig_profile(specs)
            return json.dumps(profile, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"error": str(e)}, ensure_ascii=False)

    def update_msfs_setting(self, mode, setting_key, new_value, commit_immediately=False):
        try:
            if commit_immediately:
                res = flight_rig_optimizer.update_msfs_user_cfg_setting(mode, setting_key, new_value, create_backup=True)
                flight_rig_optimizer.unstage_msfs_setting(mode, setting_key)
                return json.dumps(res, ensure_ascii=False)
            res = flight_rig_optimizer.stage_msfs_setting(mode, setting_key, new_value)
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def apply_recommended_msfs_settings(self, mode, flight_profile='LINER', vr_refresh_rate=72, preferred_display_id=None):
        try:
            res = flight_rig_optimizer.apply_recommended_msfs_settings(mode, flight_profile=flight_profile, vr_refresh_rate=vr_refresh_rate, preferred_display_id=preferred_display_id)
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def get_user_cfg_backups(self):
        try:
            backups = flight_rig_optimizer.get_available_user_cfg_backups()
            return json.dumps(backups, ensure_ascii=False)
        except Exception as e:
            return json.dumps([], ensure_ascii=False)

    def restore_user_cfg_backup(self, backup_name):
        try:
            res = flight_rig_optimizer.restore_user_cfg_backup(backup_name)
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def delete_user_cfg_backup(self, backup_name):
        try:
            res = flight_rig_optimizer.delete_user_cfg_backup(backup_name)
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def open_user_cfg_folder(self):
        try:
            res = flight_rig_optimizer.open_user_cfg_folder()
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def restore_original_user_cfg(self):
        try:
            res = flight_rig_optimizer.restore_original_user_cfg()
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def get_custom_profiles(self):
        try:
            profiles = flight_rig_optimizer.get_custom_profiles()
            return json.dumps(profiles, ensure_ascii=False)
        except Exception as e:
            return json.dumps([], ensure_ascii=False)

    def save_custom_profile(self, profile_name, overwrite_id=None, mode=None):
        try:
            res = flight_rig_optimizer.save_custom_profile(profile_name, overwrite_id=overwrite_id, mode=mode)
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def check_profile_changes(self, profile_id):
        try:
            res = flight_rig_optimizer.check_profile_changes(profile_id)
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def rename_custom_profile(self, profile_id, new_name):
        try:
            res = flight_rig_optimizer.rename_custom_profile(profile_id, new_name)
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def activate_custom_profile(self, profile_id):
        try:
            res = flight_rig_optimizer.activate_custom_profile(profile_id)
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def delete_custom_profile(self, profile_id):
        try:
            res = flight_rig_optimizer.delete_custom_profile(profile_id)
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def ensure_active_profile_applied(self):
        try:
            res = flight_rig_optimizer.ensure_active_profile_applied()
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def apply_staged_settings_to_user_cfg(self):
        try:
            res = flight_rig_optimizer.apply_staged_user_cfg_to_disk()
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def reset_staged_msfs_setting(self, mode, setting_key):
        try:
            res = flight_rig_optimizer.unstage_msfs_setting(mode, setting_key)
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def reset_all_staged_msfs_settings(self):
        try:
            res = flight_rig_optimizer.reset_all_staged_msfs_settings()
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def get_msfs_graphics_runtime_status(self, force_optishade_refresh=False):
        try:
            res = flight_rig_optimizer.get_msfs_graphics_runtime_status(force_optishade_refresh=bool(force_optishade_refresh))
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def reload_msfs_user_cfg(self):
        try:
            res = flight_rig_optimizer.reload_msfs_user_cfg()
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def get_system_tuning_status(self):
        try:
            res = flight_rig_optimizer.get_system_tuning_status()
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def get_sim_maintenance_status(self):
        try:
            res = flight_rig_optimizer.get_sim_maintenance_status()
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def toggle_community_safe_update_mode(self, target_action=None):
        try:
            res = flight_rig_optimizer.toggle_community_safe_update_mode(target_action)
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def run_sim_maintenance_action(self, action_id):
        try:
            res = flight_rig_optimizer.run_sim_maintenance_action(str(action_id))
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def set_system_game_mode(self, enable):
        try:
            ok = flight_rig_optimizer.set_windows_game_mode(bool(enable))
            refreshed = flight_rig_optimizer.get_system_tuning_status()
            refreshed["status"] = "success" if ok else "error"
            refreshed["success"] = ok
            refreshed["message"] = "Game mode updated successfully." if ok else "Failed to update Game mode in Windows registry."
            return json.dumps(refreshed, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e), "success": False}, ensure_ascii=False)

    def set_system_power_plan(self, plan_guid):
        try:
            ok = flight_rig_optimizer.set_windows_power_plan(str(plan_guid))
            refreshed = flight_rig_optimizer.get_system_tuning_status()
            refreshed["status"] = "success" if ok else "error"
            refreshed["success"] = ok
            refreshed["message"] = "Power plan updated successfully." if ok else "Failed to activate power plan."
            return json.dumps(refreshed, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e), "success": False}, ensure_ascii=False)

    def open_windows_graphics_settings(self):
        try:
            ok = flight_rig_optimizer.open_windows_graphics_settings()
            return json.dumps({"status": "ok" if ok else "error"}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def launch_gpu_control_app(self):
        try:
            ok = flight_rig_optimizer.launch_gpu_control_app()
            return json.dumps({"status": "ok" if ok else "error"}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def open_windows_power_options(self):
        try:
            ok = flight_rig_optimizer.open_windows_power_options()
            return json.dumps({"status": "ok" if ok else "error"}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def open_shader_cache_settings(self):
        try:
            ok = flight_rig_optimizer.open_shader_cache_settings()
            return json.dumps({"status": "ok" if ok else "error"}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def set_system_hags(self, enable):
        try:
            res = flight_rig_optimizer.set_windows_hags(bool(enable))
            refreshed = flight_rig_optimizer.get_system_tuning_status()
            refreshed["operation_result"] = res
            return json.dumps(refreshed, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e), "success": False}, ensure_ascii=False)

    def purge_shader_cache(self):
        try:
            res = flight_rig_optimizer.purge_shader_cache()
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e), "success": False}, ensure_ascii=False)

    def open_nvidia_control_panel(self):
        try:
            ok = flight_rig_optimizer.open_nvidia_control_panel()
            return json.dumps({"status": "ok" if ok else "error"}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def open_windows_disk_cleanup(self):
        try:
            ok = flight_rig_optimizer.open_windows_disk_cleanup()
            return json.dumps({"status": "ok" if ok else "error"}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def get_local_api_token(self):
        """Per-process secret the desktop window sends as X-SceneryX-Token to the local REST server (127.0.0.1:8383)."""
        import local_api_security
        return local_api_security.get_local_api_token()

    def open_external_url(self, url):
        try:
            import webbrowser
            if url and (url.startswith("http://") or url.startswith("https://")):
                webbrowser.open(url)
                return json.dumps({"status": "ok"}, ensure_ascii=False)
            return json.dumps({"status": "error", "message": "Invalid URL protocol"}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def apply_all_recommended_system_tweaks(self):
        try:
            res = flight_rig_optimizer.apply_all_recommended_system_tweaks()
            res["status"] = "success"
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e), "success": False}, ensure_ascii=False)

    def start_flight_blackbox(self, flight_name, dep_icao, arr_icao, aircraft):
        try:
            st = get_settings()
            fm = st.get('flight_mode', {})
            is_corridor = bool(fm.get('active') and fm.get('profile') in ('DIRECT', 'CORRIDOR', 'SIMBRIEF'))
            has_active_simbrief = bool(fm.get('active') and fm.get('profile') == 'SIMBRIEF')

            if has_active_simbrief:
                sb = fm.get('simbrief_flight') or flight_perf_tracker.get_simbrief_flight_plan(force_refresh=True)
                if sb and isinstance(sb, dict):
                    sb_orig = sb.get('origin', {}).get('icao')
                    sb_dest = sb.get('destination', {}).get('icao')
                    if sb_orig and (not dep_icao or dep_icao == 'DEP'): dep_icao = sb_orig
                    if sb_dest and (not arr_icao or arr_icao == 'ARR'): arr_icao = sb_dest

            res = flight_perf_tracker.BLACKBOX.start(flight_name=flight_name, dep=dep_icao, arr=arr_icao, aircraft=aircraft)
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def stop_flight_blackbox(self):
        try:
            res = flight_perf_tracker.BLACKBOX.stop()
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def get_resumable_blackbox_session(self):
        try:
            res = flight_perf_tracker.BLACKBOX.get_resumable_session()
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"has_resumable": False, "error": str(e)}, ensure_ascii=False)

    def resume_flight_blackbox(self):
        try:
            res = flight_perf_tracker.BLACKBOX.resume_session()
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def end_resumable_blackbox_session(self, generate_report=True):
        try:
            res = flight_perf_tracker.BLACKBOX.end_resumable_session(generate_report=bool(generate_report))
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def resolve_monitoring_on_exit(self, keep_for_resume=True):
        try:
            if keep_for_resume:
                flight_perf_tracker.BLACKBOX.suspend_for_resume()
            else:
                flight_perf_tracker.BLACKBOX.stop()

            if self._is_sim_running_guard():
                info = self._get_active_isolation_info()
                return json.dumps({
                    "status": "ok",
                    "needs_sim_running_prompt": True,
                    "has_isolation": bool(info["has_any_isolation"]),
                    "isolated_count": int(info["disabled_count"]),
                }, ensure_ascii=False)

            self.exit_app(restore=True)
            return json.dumps({"status": "ok", "needs_sim_running_prompt": False, "needs_flight_mode_prompt": False}, ensure_ascii=False)
        except Exception as e:
            self.exit_app(restore=False)
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def _parse_version_tuple(self, ver_str):
        if not ver_str:
            return (0, 0, 0)
        m = re.search(r'(\d+)\.(\d+)\.(\d+)', str(ver_str))
        if m:
            return (int(m.group(1)), int(m.group(2)), int(m.group(3)))
        return (0, 0, 0)

    @staticmethod
    def _normalize_version_tag(ver_str):
        if not ver_str:
            return ver_str
        return re.sub(r'^RC_v?', 'PRO_', str(ver_str).strip(), flags=re.IGNORECASE)

    def _get_current_app_version(self):
        if IS_LITE:
            return APP_VERSION
        # 1. Read bundled web/index.html version string first
        try:
            html_path = get_resource_file_path(os.path.join('web', 'index.html'))
            if html_path and os.path.exists(html_path):
                with open(html_path, 'r', encoding='utf-8', errors='ignore') as f:
                    content = f.read()
                m = re.search(r'title="SceneryX\s+((?:PRO_|LITE_|RC_(?:v)?)\d+\.\d+\.\d+(?:-LITE)?)"', content)
                if not m:
                    m = re.search(r'((?:PRO_|LITE_|RC_(?:v)?)\d+\.\d+\.\d+(?:-LITE)?)\s*(?:â€¢\s*)?&copy;', content)
                if m:
                    return self._normalize_version_tag(m.group(1).strip())
        except Exception:
            pass
        # 2. Fallback to Windows Registry
        try:
            import winreg
            for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
                try:
                    with winreg.OpenKey(root, r"Software\SceneryX") as key:
                        val, _ = winreg.QueryValueEx(key, "Version")
                        if val:
                            return self._normalize_version_tag(str(val).strip())
                except Exception:
                    continue
        except Exception:
            pass
        return self._normalize_version_tag(APP_VERSION or ("LITE_1.1.0" if IS_LITE else "PRO_1.1.0"))

    PATCHES_REPO_RAW_BASE = "https://raw.githubusercontent.com/wildbill75/SceneryX/Updates/patches"
    PATCHES_MANIFEST_URL = "https://raw.githubusercontent.com/wildbill75/SceneryX/Updates/patches/version.json"

    _PATCH_1_1_1_CHANGELOG_BODY = (
        "**Release Date:** October 18, 2026\n"
        "**Channel:** `Updates/patches`\n\n"
        "## What's New & Fixed\n\n"
        "### 1. My Rig â€” Update & Cache Cleaner\n"
        "- **Safe Update Mode (Community Quarantine):** Added 1-click Community folder quarantine (`PREPARE FOR UPDATE` / restore) in **My Rig > Update & Cache Cleaner** to safely park and restore your Community add-ons before and after MSFS Sim Updates.\n"
        "- **MSFS & GPU Shader Cache Cleaner:** Added real-time scanning and 1-click cleanup (`PURGE ALL CACHES` or individual purge) for MSFS SceneryIndexes, Rolling Cache, StreamedPackages cache, WASM/Aircraft state caches, and DirectX / NVIDIA / AMD GPU Shader Caches.\n\n"
        "### 2. Live Telemetry & MSFS In-Game Panel Synchronization\n"
        "- **Bi-Directional Monitoring Sync:** Starting or stopping Flight Monitoring from either the MSFS In-Game Panel or the SceneryX desktop app now synchronizes immediately across both interfaces.\n"
        "- **Real-Time Sidebar Counter:** Fixed the `TELEMETRY` elapsed time counter badge (`00:01`, `00:02`...) in the left navigation bar so it updates live as soon as monitoring starts.\n"
        "- **30S Trend Sparkline Control:** Clicking `STOP MONITORING` now immediately halts the live `30S TREND` graph and returns the telemetry display to `STANDBY`.\n"
        "- **Post-Flight Report Generation:** Resolved an issue where stopping telemetry from the In-Game Panel did not trigger flight report generation in SceneryX.\n\n"
        "### 3. Route & Airport City Name Harmonization & Onboarding Fix\n"
        "- **Clean Metropolitan City Names:** Harmonized airport city labels across SimBrief plans, Live Flight Monitoring, and Post-Flight Reports (e.g., `LGAV (Athens)` instead of municipality names like `Spata-Artemida`).\n"
        "- **Onboarding Flight Optimizer Restore:** Fixed an issue where the `FLIGHT OPTIMIZER` sidebar menu remained hidden at the end of the interactive onboarding tour until clicking on the map.\n\n"
        "### 4. Automated Update & Patch Pipeline\n"
        "- **Unified Versioning (`PRO_1.1.1`):** Unified release versioning into `PRO_X.X.X` and `LITE_X.X.X`.\n"
        "- **Automatic Update Detection:** SceneryX automatically checks the `Updates/patches` Git branch on startup and offers 1-click patch installation while preserving all user settings, custom profiles, and scenery states.\n"
        "- **Post-Update Changelog Modal:** Displays the patch release notes (`README.md`) automatically after installing an update."
    )

    _PATCH_1_1_2_CHANGELOG_BODY = (
        "**Release Date:** October 19, 2026\n"
        "**Channel:** `Updates/patches`\n\n"
        "## What's New & Fixed\n\n"
        "### 1. MSFS In-Game Panel â€” Live Graphics Tuning Accordion & 5-Pin Header\n"
        "- **Live RAM Graphics Tuning (No Restart Required):** Added an expandable accordion in the MSFS In-Game Panel allowing real-time in-flight adjustment of the 8 live-modifiable MSFS graphics settings (`Max FPS`, `Volumetric Clouds`, `Terrain Pre-Caching`, `Terrain Shadows`, `Buildings`, `Trees`, `Plants`, and `Grass`).\n"
        "- **Dual-Write RAM + Profile Persistence:** Clicking `APPLY` injects the changes directly into MSFS memory (2D & VR) and automatically saves them into your active SceneryX profile and `UserCfg.opt`.\n"
        "- **Customizable 5-Pin Top Bar:** Pin up to 5 favorite parameters to keep their live values visible at a glance when the accordion is collapsed.\n"
        "- **Smart Cloud Override Protection:** Manually changing `Volumetric Clouds` and clicking `APPLY` while in flight automatically turns `Auto Cloud Recovery` `OFF` so your manual cloud setting is respected.\n\n"
        "### 2. Smart LOD & Auto Cloud Recovery Enhancements\n"
        "- **Live Cloud Quality Display & Ultra Boost:** Added real-time `LIVE : LOW / MEDIUM / HIGH / ULTRA` cloud quality indicators in both the MSFS In-Game Panel and the SceneryX Smart LOD window, with automatic recovery and boost up to `ULTRA` when GPU headroom allows.\n"
        "- **Instant Smart LOD Re-Engagement:** Resolved an issue in the In-Game Panel where re-enabling `SMART LOD REGULATION` (`ON`) after manual slider overrides required toggling `ON/OFF` twice to resume automatic regulation.\n\n"
        "### 3. Post-Flight Report â€” Velocity-Aware Timeline Zoom & Pan\n"
        "- **Duration-Scaled & Velocity-Aware Wheel Zoom:** Redesigned the Post-Flight Report chart zoom to scale dynamically with flight duration and mouse wheel scroll speed, making zooming into long flights effortless.\n"
        "- **Hard-Stop Minimum Window (No Disappearing Graphs):** Added a strict minimum 8-sample zoom floor (`minSpan`) and synchronized drag-to-pan across all flight report charts so curves never disappear at maximum zoom."
    )

    _PATCH_1_1_3_CHANGELOG_BODY = (
        "**Release Date:** October 19, 2026\n"
        "**Channel:** `Updates/patches`\n\n"
        "## What's New & Fixed\n\n"
        "### 1. MSFS In-Game Panel â€” Independent Auto Cloud Recovery, Per-Setting Reset (`â†º`) & Enlarged Controls\n"
        "- **Independent Auto Cloud Recovery:** `AUTO CLOUD RECOVERY` now operates independently even when `SMART LOD REGULATION` (`TLOD`/`OLOD`) is turned `OFF`, continuously monitoring FPS/MainThread headroom and displaying real-time `LIVE : LOW / MEDIUM / HIGH / ULTRA` cloud status.\n"
        "- **Per-Setting Baseline Reset (`â†º`):** Added individual reset (`â†º`) buttons next to each of the 8 hot-swappable graphics parameters in the In-Game Panel to instantly restore any setting back to its pre-flight baseline.\n"
        "- **Refined Cockpit UI Ergonomics:** Enlarged the Live Graphics Tuning accordion controls, quick-pin badges, and default cockpit panel dimensions for effortless readability in both 2D and VR.\n\n"
        "### 2. MSFS 2024 Store / Marketplace (`StreamedPackages`) Detection & Startup Modal Queue\n"
        "- **Multi-Source Package Snapshot Tracking:** Upgraded `library_snapshot.json` to track all installed packages per airport across `Community`, `Official`, and `MSFS 2024 StreamedPackages`. Installing a new Store/Marketplace or Community airport for an ICAO that already had a base package now reliably triggers the **Library Changes Detected** modal on startup.\n"
        "- **Non-Overlapping Startup Modal Sequence:** Synchronized startup modals so Background Tools alerts (`AutoFPS` / `OFXR`) wait until you close the **Library Changes Detected** summary instead of overlapping it.\n\n"
        "### 3. Interactive Onboarding Tour Expansion (29 Steps) & First-Launch Indexing Polish\n"
        "- **New Guided Tour Steps:** Added dedicated interactive steps for **My Rig > Update & Cache Cleaner** (Safe Update Quarantine & Shader/WASM Cache Purge), updated **In-Game Panel in Cockpit** (Smart LOD & Performance Telemetry), and added **In-Flight Live Graphics Controls** (hot-swappable settings & 5-pin quick bar).\n"
        "- **Streamlined First-Launch Indexing:** Prevented redundant pre-disclaimer library scans on first launch and ensured instant ICAO search indexing and GSX profile badge initialization right after the initial database build."
    )

    _PATCH_1_1_4_CHANGELOG_BODY = (
        "**Release Date:** October 20, 2026\n"
        "**Channel:** `Updates/patches`\n\n"
        "## What's New & Fixed\n\n"
        "### 1. Smart LOD Governor & MSFS In-Game Panel â€” Live Memory Engine & Manual Mode Fix\n"
        "- **MSFS 2024 Live Memory Offset & Automatic Signature Scanner:** Updated the Win32 Memory Engine base offset (`0x0A80B024`) for the latest `FlightSimulator2024.exe` build and added an automatic `.data` signature scanner so live `TLOD`, `OLOD`, `Clouds`, and hot-swappable graphics writes attach in Read/Write mode across all MSFS 2024 updates.\n"
        "- **Persistent Manual Mode (`MAN`) Disengagement:** Fixed an issue in both the MSFS In-Game Panel and the SceneryX internal Smart LOD window where disabling Smart LOD (`OFF`) or disengaging directly by dragging the `TLOD` / `OLOD` sliders caused Smart LOD to snap back to `ON` after ~2 seconds.\n"
        "- **Automatic In-Game Panel Refresh on Startup:** SceneryX Pro now automatically refreshes the installed **SceneryX In-Game Panel** in your MSFS `Community` folder on startup whenever a patch update is applied.\n\n"
        "### 2. Custom Graphics Profiles â€” Independent Profile Saving & Switching Fix\n"
        "- **Protected Active Profile Presets:** Changing individual settings in the Graphics Settings matrix no longer silently overwrites the currently active `.profile.json` file on disk before clicking `SAVE PROFILE`, allowing you to tweak settings and save them as a brand-new profile (e.g., `2D Display ULTRA`) without altering your baseline profile (`2D Display Standard`).\n"
        "- **Instant Matrix Refresh on Profile Switch:** Selecting a profile from the dropdown immediately loads and renders that profile's exact saved configuration in the Graphics Settings matrix and applies it to `UserCfg.opt`."
    )

    _PATCH_1_1_6_CHANGELOG_BODY = (
        "**Release Date:** October 21, 2026\n"
        "**Channel:** `Updates/patches`\n\n"
        "## What's New & Fixed (Includes v1.1.5 & v1.1.6)\n\n"
        "### 1. MSFS 2020/2024 In-Game Panel (`sceneryx-ingame-panel`)\n"
        "- **Dynamic Auto-Height Window:** The MSFS In-Game Panel now automatically wraps its vertical height to match its content in real time (when expanding/collapsing the Live Graphics drawer or switching between Offline/Online states) while remaining horizontally resizable.\n"
        "- **Full EN/FR Localization & Contextual Tooltips:** Added full English and French localization synchronized with SceneryX, plus resilient hover tooltips across all Live Graphics controls, Smart LOD sliders, Cloud Recovery, and Performance metrics.\n"
        "- **Clean Package Naming & Auto-Refresh:** Standardized the Community package folder name to `sceneryx-ingame-panel` (automatically migrating legacy panel folders on startup) and preserved the `SCENERY X` panel header.\n\n"
        "### 2. Smart LOD Governor & Live Memory Engine\n"
        "- **MSFS 2024 Live Memory Offset & Signature Scanner:** Updated the Win32 Memory Engine base offset (`0x0A80B024`) for the latest `FlightSimulator2024.exe` build and added an automatic `.data` signature scanner so live `TLOD`, `OLOD`, `Clouds`, and hot-swappable graphics writes attach reliably in Read/Write mode.\n"
        "- **Persistent Manual Mode (`MAN`) Disengagement:** Fixed an issue in both the MSFS In-Game Panel and the SceneryX Smart LOD window where disabling Smart LOD (`OFF`) or dragging the `TLOD` / `OLOD` sliders manually caused Smart LOD to snap back to `ON` after ~2 seconds.\n\n"
        "### 3. Custom Graphics Profiles & Scenery / GSX Conflict Scanner\n"
        "- **Independent Profile Saving & Switching:** Modifying individual settings in the Graphics Settings matrix no longer overwrites the active `.profile.json` file before clicking `SAVE PROFILE`, and switching profiles immediately refreshes the matrix and `UserCfg.opt`.\n"
        "- **Duplicate Scenery & GSX Detection Fix:** Restored full multi-layer duplicate airport detection across `Community`, `Official`, `StreamedPackages`, and Addon Linker folders, as well as GSX profile conflict scanning during package rescans."
    )

    _PATCH_1_1_6_CHANGELOG_BODY_FR = (
        "**Date de publication :** 21 Octobre 2026\n"
        "**Canal :** `Updates/patches`\n\n"
        "## Nouveautés et Corrections (Inclut v1.1.5 & v1.1.6)\n\n"
        "### 1. Panneau en jeu MSFS 2020/2024 (`sceneryx-ingame-panel`)\n"
        "- **Ajustement automatique de la hauteur :** Le panneau en jeu MSFS adapte désormais automatiquement sa hauteur verticale à son contenu en temps réel (ouverture/fermeture du tiroir Live Graphics, passage Hors-ligne / En ligne) tout en restant redimensionnable en largeur.\n"
        "- **Traduction complète EN/FR & Info-bulles contextuelles :** Ajout de la localisation complète en français et en anglais synchronisée avec SceneryX, ainsi que d'info-bulles contextuelles sur l'ensemble des réglages Live Graphics, curseurs Smart LOD, Auto Cloud Recovery et jauges de performance.\n"
        "- **Nommage unifié & Mise à jour auto :** Le package Community se nomme désormais `sceneryx-ingame-panel` (avec migration automatique de l'ancien dossier au démarrage) tout en conservant le titre `SCENERY X` dans l'en-tête.\n\n"
        "### 2. Régulation Smart LOD & Moteur Mémoire Temps Réel\n"
        "- **Offset mémoire MSFS 2024 & Scanner de signature :** Mise à jour de l'offset mémoire (`0x0A80B024`) pour la dernière version de `FlightSimulator2024.exe` avec scanner automatique de signature `.data` assurant l'écriture en direct (`TLOD`, `OLOD`, `Nuages` et réglages graphiques).\n"
        "- **Maintien du mode Manuel (`MAN`) :** Correction d'un bug dans le panneau en jeu et la fenêtre Smart LOD où la désactivation du Smart LOD (`OFF`) ou le déplacement manuel des curseurs `TLOD` / `OLOD` réactivait le mode `ON` au bout de 2 secondes.\n\n"
        "### 3. Profils Graphiques & Détection des doublons Scènes / GSX\n"
        "- **Sauvegarde et bascule de profils indépendantes :** Modifier un réglage dans la matrice graphique n'écrase plus le fichier `.profile.json` actif avant d'avoir cliqué sur `SAUVEGARDER LE PROFIL`, et le changement de profil met immédiatement à jour la matrice et `UserCfg.opt`.\n"
        "- **Détection des doublons Scènes & GSX :** Restauration complète de la détection des doublons d'aéroports multi-dossiers (`Community`, `Official`, `StreamedPackages`, Addon Linker) et des conflits de profils GSX lors du Re-scan Packages."
    )

    _PATCH_1_1_7_CHANGELOG_BODY = (
        "**Release Date:** October 21, 2026\n"
        "**Channel:** `Updates/patches`\n\n"
        "## What's New & Fixed (Includes v1.1.5, v1.1.6 & v1.1.7)\n\n"
        "### 1. GSX Pro Manager & Interactive Map Rendering\n"
        "- **Smart `.ini` + `.py` Companion Bundling:** Fixed an issue where GSX profile archives containing both an `.ini` configuration file and a companion `.py` Python customization script with a Flightsim.to hash in the filename (e.g., `lpma-7ryin1-amsim-zwackelpeter.ini` + `lpma-amsim-zwackelpeter.py`) were flagged as conflicting `DUPLICATE` profiles instead of being bundled into a single unified profile with the `+ Python Script` badge.\n"
        "- **Unified Enable / Disable / Delete / Duplicate Resolution:** Enabling, disabling, deleting, or resolving duplicates for a GSX profile now keeps its `.ini` configuration and `.py` companion script synchronized together.\n"
        "- **Smooth Map Zoom & Tile Rendering:** Eliminated bright square tile artifacts during map zooming/panning (`mix-blend-mode` fix) and optimized off-screen tile buffering for faster, seamless map transitions.\n\n"
        "### 2. MSFS 2020/2024 In-Game Panel (`sceneryx-ingame-panel`) — VR Stability Fix\n"
        "- **VR VRAM & Render-Target Stability Fix:** Resolved a critical CoherentGT `resize` feedback loop (`content-fit` / `sendUpdatePanelSize`) that continuously reallocated 3D VR panel render-target textures in VRAM when opening the In-Game Panel in VR with high-VRAM aircraft (e.g., Fenix A320).\n"
        "- **Full EN/FR Localization & Contextual Tooltips:** Added full English and French localization synchronized with SceneryX, plus resilient hover tooltips across all Live Graphics controls, Smart LOD sliders, Cloud Recovery, and Performance metrics.\n"
        "- **Clean Package Naming & Auto-Refresh:** Standardized the Community package folder name to `sceneryx-ingame-panel` (automatically migrating legacy panel folders on startup) and preserved the `SCENERY X` panel header.\n\n"
        "### 3. Smart LOD Governor & Live Memory Engine\n"
        "- **MSFS 2024 Live Memory Offset & Signature Scanner:** Updated the Win32 Memory Engine base offset (`0x0A80B024`) for the latest `FlightSimulator2024.exe` build and added an automatic `.data` signature scanner so live `TLOD`, `OLOD`, `Clouds`, and hot-swappable graphics writes attach reliably in Read/Write mode.\n"
        "- **Persistent Manual Mode (`MAN`) Disengagement:** Fixed an issue in both the MSFS In-Game Panel and the SceneryX Smart LOD window where disabling Smart LOD (`OFF`) or dragging the `TLOD` / `OLOD` sliders manually caused Smart LOD to snap back to `ON` after ~2 seconds.\n\n"
        "### 4. Custom Graphics Profiles, Settings Persistence & Conflict Scanner\n"
        "- **Atomic `settings.json` Persistence:** Protected user preferences (language, theme, close action, scan paths, SimBrief ID) against concurrent read/write resets during patches or background scans.\n"
        "- **Independent Profile Saving & Switching:** Modifying individual settings in the Graphics Settings matrix no longer overwrites the active `.profile.json` file before clicking `SAVE PROFILE`, and switching profiles immediately refreshes the matrix and `UserCfg.opt`.\n"
        "- **Duplicate Scenery & GSX Detection Fix:** Restored full multi-layer duplicate airport detection across `Community`, `Official`, `StreamedPackages`, and Addon Linker folders."
    )

    _PATCH_1_1_7_CHANGELOG_BODY_FR = (
        "**Date de publication :** 21 Octobre 2026\n"
        "**Canal :** `Updates/patches`\n\n"
        "## Nouveautés et Corrections (Inclut v1.1.5, v1.1.6 & v1.1.7)\n\n"
        "### 1. Gestionnaire GSX Pro & Fluidité de la Carte\n"
        "- **Fusion intelligente des profils `.ini` + `.py` compagnon :** Correction d'un problème où les archives GSX contenant à la fois un fichier `.ini` et un script Python `.py` avec un identifiant Flightsim.to différent dans le nom (ex. `lpma-7ryin1-amsim-zwackelpeter.ini` + `lpma-amsim-zwackelpeter.py`) étaient détectées à tort comme deux profils en conflit (`DUPLICATE`) au lieu d'être regroupées en un seul profil complet avec le badge `+ Python Script`.\n"
        "- **Synchronisation Activation / Désactivation / Suppression :** L'activation, la désactivation, la suppression ou la résolution de doublons sur un profil GSX conserve et gère désormais systématiquement le couple `.ini` + `.py` ensemble.\n"
        "- **Fluidité du zoom et du rendu de la carte :** Suppression des carrés clairs de superposition lors du zoom/déplacement de la carte et optimisation du cache de dalles pour des transitions fluides et sans artefacts.\n\n"
        "### 2. Panneau en jeu MSFS 2020/2024 (`sceneryx-ingame-panel`) — Correctif VR & VRAM\n"
        "- **Correction de la saturation VRAM en VR :** Suppression de la boucle de redimensionnement CoherentGT (`content-fit` / `sendUpdatePanelSize`) qui réallouait en continu les textures 3D du panneau en VRAM lors de l'ouverture du panneau en VR sur les appareils lourds (ex. Fenix A320).\n"
        "- **Traduction complète EN/FR & Info-bulles contextuelles :** Ajout de la localisation complète en français et en anglais synchronisée avec SceneryX, ainsi que d'info-bulles contextuelles sur l'ensemble des réglages Live Graphics, curseurs Smart LOD, Auto Cloud Recovery et jauges de performance.\n"
        "- **Nommage unifié & Mise à jour auto :** Le package Community se nomme désormais `sceneryx-ingame-panel` (avec migration automatique de l'ancien dossier au démarrage) tout en conservant le titre `SCENERY X` dans l'en-tête.\n\n"
        "### 3. Régulation Smart LOD & Moteur Mémoire Temps Réel\n"
        "- **Offset mémoire MSFS 2024 & Scanner de signature :** Mise à jour de l'offset mémoire (`0x0A80B024`) pour la dernière version de `FlightSimulator2024.exe` avec scanner automatique de signature `.data` assurant l'écriture en direct (`TLOD`, `OLOD`, `Nuages` et réglages graphiques).\n"
        "- **Maintien du mode Manuel (`MAN`) :** Correction d'un bug dans le panneau en jeu et la fenêtre Smart LOD où la désactivation du Smart LOD (`OFF`) ou le déplacement manuel des curseurs `TLOD` / `OLOD` réactivait le mode `ON` au bout de 2 secondes.\n\n"
        "### 4. Profils Graphiques, Sauvegarde des Paramètres & Détection des Doublons\n"
        "- **Protection atomique de `settings.json` :** Sécurisation des préférences utilisateur (langue, thème, fermeture dans la barre des tâches, dossiers de scan, identifiant SimBrief) contre toute réinitialisation lors des mises à jour ou scans simultanés.\n"
        "- **Sauvegarde et bascule de profils indépendantes :** Modifier un réglage dans la matrice graphique n'écrase plus le fichier `.profile.json` actif avant d'avoir cliqué sur `SAUVEGARDER LE PROFIL`, et le changement de profil met immédiatement à jour la matrice et `UserCfg.opt`.\n"
        "- **Détection des doublons Scènes & GSX :** Restauration complète de la détection des doublons d'aéroports multi-dossiers (`Community`, `Official`, `StreamedPackages`, Addon Linker)."
    )

    _PATCH_1_1_8_CHANGELOG_BODY = (
        "**Release Date:** October 22, 2026\n"
        "**Channel:** `Updates/patches`\n\n"
        "## What's New & Fixed (Includes v1.1.5, v1.1.6, v1.1.7 & v1.1.8)\n\n"
        "### 1. Scenery Scanner & Conflict Resolution Persistence\n"
        "- **Strict Non-Airport Scenery Exclusion & Immunity:** Completely excluded and protected all non-airport scenery packages (City & Sightseeing packs such as SamScene3D, Landmarks, POI, Photogrammetry, Asobo/Microsoft non-airport scenery & Red Bull Air Race packs, Bridges, Vessels/Marinas, VFR Obstacles, Powerlines, Night Lighting, and Terrain/DEM Mesh) from being flagged as airports or disabled during conflict resolution.\n"
        "- **Persistent Conflict Resolution Choices (`resolved_conflicts`):** Your choices in the **Scenery Conflict Detected** modal are now permanently saved in `settings.json` and synchronized across all `Content.xml` locations (including MSFS 2024 `StreamedPackages` handcrafted airports), so you never have to answer the same conflict prompt twice on startup.\n\n"
        "### 2. MSFS 2020/2024 In-Game Panel (`sceneryx-ingame-panel`) — VR & 2D Auto-Fit\n"
        "- **VR Stability & Native Auto-Fit Sizing:** Resolved the CoherentGT `ON_VIEW_RESIZED` feedback loop in VR and implemented native Asobo one-shot vertical auto-fit when expanding/collapsing the Live Graphics drawer or switching Offline/Online in both 2D and VR.\n"
        "- **Full EN/FR Localization & Contextual Tooltips:** Added full English and French localization synchronized with SceneryX, plus instant hover tooltips across all controls.\n\n"
        "### 3. GSX Pro Manager, Smart LOD & Map Rendering\n"
        "- **Smart `.ini` + `.py` Companion Bundling:** GSX profile archives containing both an `.ini` file and a companion `.py` script with a Flightsim.to hash in the filename are now paired into a single unified profile (`+ Python Script`).\n"
        "- **MSFS 2024 Live Memory Offset & Manual Mode (`MAN`) Fix:** Updated the Win32 Memory Engine offset + signature scanner for MSFS 2024 and fixed Smart LOD snapping back to `ON` after manual overrides.\n"
        "- **Smooth Map Zoom & Tile Rendering:** Eliminated bright square tile artifacts during map zooming/panning."
    )

    _PATCH_1_1_8_CHANGELOG_BODY_FR = (
        "**Date de publication :** 22 Octobre 2026\n"
        "**Canal :** `Updates/patches`\n\n"
        "## Nouveautés et Corrections (Inclut v1.1.5, v1.1.6, v1.1.7 & v1.1.8)\n\n"
        "### 1. Scanner de Scènes & Mémorisation des Conflits\n"
        "- **Exclusion stricte et immunité des scènes hors-aéroports :** Exclusion et protection intégrales de tous les packs qui ne sont pas des aéroports (packs de villes et tourisme type SamScene3D `sightseeing`, monuments/Landmarks, POI, photogrammétrie, scènes Asobo/Microsoft hors-aéroports, ponts, navires/marinas, obstacles VFR, lignes électriques, éclairages de nuit et mesh/relief) afin qu'ils ne soient jamais détectés comme des aéroports en conflit ni désactivés.\n"
        "- **Mémorisation permanente des choix de conflits (`resolved_conflicts`) :** Vos choix dans la fenêtre **Conflit de Scène Détecté** sont désormais enregistrés de façon permanente dans `settings.json` et synchronisés sur tous les fichiers `Content.xml` (y compris pour les aéroports Asobo `StreamedPackages`), afin de ne plus jamais reposer la même question au démarrage.\n\n"
        "### 2. Panneau en jeu MSFS 2020/2024 (`sceneryx-ingame-panel`) — VR & Auto-Fit 2D/VR\n"
        "- **Stabilité VR & Redimensionnement Auto-Fit natif :** Suppression de la boucle de redimensionnement CoherentGT en VR et ajustement vertical automatique en un coup à l'ouverture du tiroir Live Graphics en 2D comme en VR.\n"
        "- **Traduction complète EN/FR & Info-bulles :** Localisation complète en français et en anglais synchronisée avec SceneryX et info-bulles au survol de toutes les commandes.\n\n"
        "### 3. Gestionnaire GSX Pro, Smart LOD & Carte Interactive\n"
        "- **Fusion intelligente `.ini` + `.py` compagnon :** Association automatique des profils GSX `.ini` et de leur script `.py` compagnon en un seul profil unifié (`+ Python Script`).\n"
        "- **Offset mémoire MSFS 2024 & Mode Manuel (`MAN`) :** Mise à jour du moteur mémoire temps réel MSFS 2024 et maintien du mode Manuel sur les curseurs `TLOD`/`OLOD`.\n"
        "- **Fluidité de la carte :** Suppression des carrés clairs lors du zoom et du déplacement sur la carte."
    )

    _PATCH_1_2_0_CHANGELOG_BODY = (
        "**Release Date:** October 30, 2026\n"
        "**Channel:** `Updates/patches`\n\n"
        "## NEW FEATURES\n\n"
        "### 1. Interactive 3D Terrestrial Globe & Cartographic Engine\n"
        "- **2D Planisphere & 3D Terrestrial Globe (`2D Map` / `3D Globe`):** Seamlessly switch between the 2D Mercator planisphere and the new 3D Terrestrial Globe with full spherical projection, fine mouse-wheel zoom increments, 3D great-circle flight arcs, and world-space airport clustering.\n"
        "- **8 Unified Cartographic Styles & VFR / IFR Aeronautical Charts:** Choose between 4 dark cockpit themes (`Avionics Blue`, `Deep Navy`, `Carbon Dark`, `Radar Emerald`), official OpenAIP **VFR Chart** & **IFR Enroute** aeronautical overlays (controlled airspaces, VOR/NDB navaids, frequencies), **Satellite** imagery, and **Street Map** in both 2D and 3D.\n"
        "- **Real-Time Day / Night Solar Terminator & UTC / Local Timeline:** Visualize real-time daylight, twilight, and night across the world in 2D and 3D. Scrub through the 24-hour timeline (`-1H` / `+1H` or slider), toggle between **UTC (Zulu)** and **Local Time (`UTC\u00b1`)**, or sync with the **LIVE** clock.\n\n"
        "### 2. Unified Scenery & Route Optimizer + Loadout Rules Builder\n"
        "- **Custom Base Loadout Profiles (`Edit Loadout Rules`):** Create, save, and activate reusable base scenery environments (e.g., *Europe Airliners*, *North America*). Filter active sceneries by category (`Payware`, `Freeware`, `Asobo`), world regions, or individual countries.\n"
        "- **Interactive Map Airport Pinning (`Pin Airports on Map`):** Lock favorite hubs directly on the 2D map or 3D globe so they always stay enabled regardless of regional rules.\n"
        "- **Route Overlay & SimBrief Alternates Integration:** Combine any Base Loadout Profile with a **Direct A-to-B**, **En-Route Corridor**, or **SimBrief OFP** flight plan (automatically protecting departure, destination, corridor, and SimBrief alternate airports).\n\n"
        "### 3. Live Telemetry (`DEP / ARR / ACTUAL POSITION`) & Hardware-Tailored Profiles\n"
        "- **Enhanced Live Flight Telemetry Header:** Displays your planned **DEP** and **ARR** from SimBrief (or live auto-detected origin in Free Flight) alongside your aircraft's real-time **ACTUAL POSITION**.\n"
        "- **Continuous Hardware Sync & Tailored Presets:** Automatically adapts `LOW`, `OPTIMUM`, and `ULTRA` MSFS graphics profiles and Smart LOD targets to your detected CPU, GPU VRAM, RAM, and display refresh rate, and refreshes recommendations whenever a hardware upgrade is detected.\n"
        "- **Updated Interactive Onboarding Tour:** Added `NEW` feature tags and a dedicated walkthrough step for **Edit Loadout Rules & Custom Profiles**.\n\n"
        "## BUG FIXES & STABILITY\n\n"
        "### 1. 3D Globe, UI & Graphics Settings Fixes\n"
        "- **3D Globe Startup Optical Centering:** Fixed the 3D Globe horizontal offset when opening SceneryX with the Classic left sidebar active, and added `ResizeObserver` viewport tracking.\n"
        "- **MSFS Graphic Settings 2D / VR Mode Badge Sync:** Fixed the sidebar and top banner `2D` / `VR` indicator so it updates immediately when switching between `2D DISPLAY` and `VR HEADSET` tabs, and aligned all 4 quick-preset keys (`TerrainLoDFactor`, `ObjectsLoDFactor`, `OffscreenTerrainPreCaching`, `TextureResolution`).\n"
        "- **Loadout Builder Map Click & Modal Close Cleanup:** Fixed map click interception when opening another drawer over the Loadout Builder, and ensured closing the window while in Pin Mode properly restores the active loadout map preview.\n\n"
        "### 2. Backend NTFS Concurrency, Sim Guards & State Persistence\n"
        "- **Multi-Airport Bundle BGL Restoration:** Fixed orphaned `.bgl.sceneryx_off` files when switching directly between Loadout Profiles and preserved manual scenery exclusions during partial restores.\n"
        "- **Strict Simulator Locks & Mutation Mutex:** Added thread-safe re-entrant locking (`_scenery_mutation_lock`), strict simulator-running checks (`_is_sim_running_guard`) on all NTFS junction/folder operations, and frontend button debouncing.\n"
        "- **Atomic Settings & Hardware Cache Writes:** Prevented concurrent `settings.json` overwrites when saving `hardware_profile_cache.json` and eliminated false-positive RAM change loops on boot."
    )

    _PATCH_1_2_0_CHANGELOG_BODY_FR = (
        "**Date de publication :** 30 Octobre 2026\n"
        "**Canal :** `Updates/patches`\n\n"
        "## NOUVELLES FONCTIONNALITÉS\n\n"
        "### 1. Globe Terrestre 3D Interactif & Moteur Cartographique\n"
        "- **Planisphère 2D & Globe Terrestre 3D (`2D Map` / `3D Globe`) :** Basculez instantanément entre le planisphère 2D Mercator et le nouveau Globe Terrestre 3D avec projection sphérique complète, zoom progressif à la molette, trajectoires orthodromiques 3D et regroupement dynamique des aéroports.\n"
        "- **8 Styles Cartographiques Unifiés & Cartes Aéronautiques VFR / IFR :** Choisissez parmi 4 thèmes cockpit sombres (`Avionics Blue`, `Deep Navy`, `Carbon Dark`, `Radar Emerald`), les cartes aéronautiques officielles OpenAIP **VFR Chart** et **IFR Enroute** (espaces aériens contrôlés, balises VOR/NDB, fréquences), l'imagerie **Satellite** et **Street Map** en 2D comme en 3D.\n"
        "- **Terminateur Solaire Jour / Nuit & Timeline UTC / Heure Locale :** Visualisez en temps réel le jour, le crépuscule et la nuit sur la carte 2D et le globe 3D. Parcourez le cycle de 24h via le curseur ou les boutons `-1H` / `+1H`, basculez entre **UTC (Zulu)** et **Heure Locale (`UTC\u00b1`)**, ou synchronisez sur l'horloge **LIVE**.\n\n"
        "### 2. Optimiseur Unifié Scènes & Route + Éditeur de Règles (`Edit Loadout Rules`)\n"
        "- **Profils de Scènes de Base Réutilisables (`Edit Loadout Rules`) :** Créez, sauvegardez et activez vos propres profils d'environnement de base (ex. *Europe Airliners*, *North America*) en filtrant par catégorie (`Payware`, `Freeware`, `Asobo`), par région du monde ou par pays.\n"
        "- **Épinglage d'Aéroports sur la Carte (`Pin Airports on Map`) :** Épinglez vos hubs favoris d'un clic sur la carte 2D ou le globe 3D afin qu'ils restent toujours actifs quelles que soient les règles régionales.\n"
        "- **Superposition de Route & Dégagements SimBrief :** Combinez votre profil de base avec un trajet **Direct A-to-B**, un **Corridor En-Route** ou une importation **SimBrief OFP** (incluant automatiquement le départ, l'arrivée, le corridor et les aéroports de dégagement SimBrief).\n\n"
        "### 3. Télémétrie Live (`DEP / ARR / ACTUAL POSITION`) & Profils Matériels Adaptatifs\n"
        "- **Nouvel Affichage de Télémétrie de Vol :** Affiche clairement le départ (**DEP**) et l'arrivée (**ARR**) issus de l'OFP SimBrief (ou le point de départ détecté en direct en vol libre) ainsi que la position actuelle de l'avion (**ACTUAL POSITION**).\n"
        "- **Synchronisation Matérielle Continue :** Adapte dynamiquement les profils de performances (`LOW`, `OPTIMUM`, `ULTRA`) et les cibles Smart LOD selon le CPU, la VRAM GPU, la RAM et la fréquence d'écran détectés, avec mise à jour automatique en cas d'évolution matérielle.\n"
        "- **Onboarding Interactif Enrichi :** Ajout des badges `NEW` et d'une nouvelle étape dédiée à l'éditeur **Edit Loadout Rules & Profils Personnalisés**.\n\n"
        "## BUGS CORRIGÉS & STABILITÉ\n\n"
        "### 1. Corrections Globe 3D, Interface & Réglages Graphiques\n"
        "- **Centrage Optique du Globe 3D à l'Ouverture :** Correction du décalage horizontal du globe 3D au lancement lorsque le panneau latéral Classique est affiché, et ajout d'un `ResizeObserver` automatique.\n"
        "- **Mise à Jour du Badge `2D` / `VR` & Alignement des Presets Rapides :** Correction de l'indicateur `2D` / `VR` dans le menu latéral et la bannière lors du changement d'onglet (`2D DISPLAY` / `VR HEADSET`), et alignement des 4 clés des boutons rapides 2D et VR (`TerrainLoDFactor`, `ObjectsLoDFactor`, `OffscreenTerrainPreCaching`, `TextureResolution`).\n"
        "- **Nettoyage du Mode Pin & des Écouteurs de Clic Carte :** Correction de l'interception des clics carte lors de l'ouverture d'un autre tiroir par-dessus le Loadout Builder et restauration propre de l'aperçu carte à la fermeture de la fenêtres.\n\n"
        "### 2. Verrous NTFS, Protection Simulateur & Persistance des Données\n"
        "- **Restauration des BGL Multi-Aéroports :** Correction des fichiers `.bgl.sceneryx_off` orphelins lors du passage direct d'un profil Loadout à un autre et préservation des exclusions manuelles lors d'une restauration partielle.\n"
        "- **Verrous de Concurrence & Protection MSFS Actif :** Ajout d'un verrou mutex backend (`_scenery_mutation_lock`), vérification stricte de l'état de MSFS (`_is_sim_running_guard`) sur toutes les opérations NTFS et protection anti-double clic côté interface.\n"
        "- **Sauvegarde Atomique du Cache Matériel :** Remplacement des écritures brutes de `settings.json` par des lectures/écritures sécurisées et suppression de la boucle de redétection RAM au démarrage."
    )

    _PATCH_2_0_1_CHANGELOG_BODY = (
        "## BUG FIXES & FOQA CALIBRATION (v2.0.1)\n\n"
        "- **Cancel Active Rotation While MSFS Is Running:** You can now cancel or switch an active rotation from both the main Dispatch panel and the floating mini-pill even while Flight Simulator is running; active scenery isolation safely arms auto-restore on MSFS exit.\n"
        "- **Automatic MSFS Sim Clock Sync & Stale Overnight Schedule Self-Heal:** Pre-departure Dispatch clocks automatically synchronize to the live MSFS cockpit Zulu time (unless manually pinned to Real UTC) and discard stale overnight schedules.\n"
        "- **Clear Scheduled STD/STA vs. Actual Block Times (`OUT` / `OFF` / `EST`):** Dispatch now preserves the original SimBrief scheduled departure (`STD`) and arrival (`STA`) while displaying live actual pushback (`OUT`), airborne (`OFF`), and estimated arrival (`EST`) deltas separately.\n"
        "- **Zero-Flicker French Localization:** Eliminated the periodic 3–5 second visual layout jump on live panels in French mode by synchronizing DOM translation ahead of browser paint and diff-guarding live HUD updates.\n"
        "- **Blackbox Performance Telemetry Start/Stop Fix:** Fixed the start-then-immediate-stop race condition in the Shell 2.0 Performance Hub and MSFS In-Game Panel, and eliminated phantom pre-spawn Seattle (`KBFI`) departure GPS captures.\n"
        "- **Airframe-Calibrated FOQA Tail Strike & Wingtip Detection + Retroactive Cleanup:** Replaced the fixed `9.5°` / `<15 ft RA` rule with FCTM airframe-specific limits (A319/A320/A321, B737, Widebodies, Regional, Turboprops), wheel-AGL calibration, debounce, accurate phase debriefs, real structural penalties (`-30 pts` Airmanship + `C / x0.75` cap) for genuine strikes, and automatic retroactive cleanup of legacy false positives in `logbook.db`.\n"
        "- **Crash / SimConnect Disconnect Recovery & Zero-Telemetry Guards (17B):** Mid-flight crashes or disconnects can no longer falsely finalize an unfinished leg, log a bogus `DIVERTED` flight, or award landing challenges without real touchdown telemetry; rotations now stay cleanly resumable via `RESUME ROTATION`, and completed rotations hide dead resume controls."
    )

    _PATCH_2_0_1_CHANGELOG_BODY_FR = (
        "## CORRECTIONS DE BUGS & CALIBRATION FOQA (v2.0.1)\n\n"
        "- **Annulation d'une Rotation avec MSFS Lancé :** Il est désormais possible d'annuler une rotation active depuis le panneau Dispatch ou la mini-pilule même si Flight Simulator tourne ; l'isolation active arme automatiquement la restauration propre à la fermeture de MSFS.\n"
        "- **Synchronisation Automatique de l'Heure Simulateur & Correction 00:00Z :** L'horloge Dispatch se cale automatiquement sur l'heure Zulu du simulateur avant le départ (sauf verrouillage manuel sur Real UTC) et purge les horaires résiduels de la veille.\n"
        "- **Séparation Horaires Prévus (SimBrief `STD`/`STA`) vs. Horaires Réels (`OUT`/`OFF`/`EST`) :** Le départ et l'arrivée prévus issus de SimBrief restent visibles en permanence, avec les horaires réels de repoussage (`OUT`), décollage (`OFF`) et l'estimé (`EST`) affichés en dessous.\n"
        "- **Interface Française Sans Saut Visuel :** Suppression du tic/saut toutes les 3–5 secondes en mode français sur le Dispatch et les autres panneaux grâce à une traduction DOM synchrone avant affichage.\n"
        "- **Correction Enregistrement Analytique (Blackbox) :** Correction du bug qui stoppait immédiatement l'enregistrement télémétrique après le démarrage (Shell 2.0 & panneau en jeu VR/2D) et filtrage des coordonnées fantômes `KBFI` au chargement.\n"
        "- **Calibration Tail Strike / Wingtip par Avion + Nettoyage Rétroactif :** Remplacement du seuil fixe `9.5°` / `<15 ft RA` par des limites FCTM par variante d'appareil (A319/A320/A321, B737, gros-porteurs, régionaux...), hauteur roues calibrée, anti-rebond, débrief précis par phase, pénalité réelle (`-30 pts` Airmanship + plafond `C / ×0.75`) sur les vrais incidents, et nettoyage automatique des faux positifs passés dans `logbook.db`.\n"
        "- **Protection Crash / Déconnexion SimConnect & Garde-Fous Télémétrie (17B) :** Un crash ou une déconnexion en vol ne finalise plus jamais l'étape à tort en `DIVERTED` et n'accorde plus aucun défi d'atterrissage sans télémétrie réelle ; la rotation reste proprement reprenable via `RESUME ROTATION`, et le bouton est masqué une fois la rotation terminée."
    )

    DEFAULT_PATCH_CHANGELOGS = {
        "PRO_1.1.1": "# SceneryX — Patch PRO_1.1.1 (Day-One Update)\n\n" + _PATCH_1_1_1_CHANGELOG_BODY,
        "PRO_1.1.2": "# SceneryX — Patch PRO_1.1.2\n\n" + _PATCH_1_1_2_CHANGELOG_BODY,
        "PRO_1.1.3": "# SceneryX — Patch PRO_1.1.3\n\n" + _PATCH_1_1_3_CHANGELOG_BODY,
        "PRO_1.1.4": "# SceneryX — Patch PRO_1.1.4\n\n" + _PATCH_1_1_4_CHANGELOG_BODY,
        "PRO_1.1.5": "# SceneryX — Patch PRO_1.1.5\n\n" + _PATCH_1_1_4_CHANGELOG_BODY,
        "PRO_1.1.6": "# SceneryX — Patch PRO_1.1.6\n\n" + _PATCH_1_1_6_CHANGELOG_BODY,
        "PRO_1.1.7": "# SceneryX — Patch PRO_1.1.7\n\n" + _PATCH_1_1_7_CHANGELOG_BODY,
        "PRO_1.1.8": "# SceneryX — Patch PRO_1.1.8\n\n" + _PATCH_1_1_8_CHANGELOG_BODY,
        "PRO_1.2.0": "# SceneryX — Release PRO_1.2.0\n\n" + _PATCH_1_2_0_CHANGELOG_BODY,
        "PRO_2.0.0": "# SceneryX — Release PRO_2.0.0\n\n" + _PATCH_1_2_0_CHANGELOG_BODY,
        "PRO_2.0.1": "# SceneryX — Patch PRO_2.0.1\n\n" + _PATCH_2_0_1_CHANGELOG_BODY,
        "LITE_1.1.5": "# SceneryX — Patch LITE_1.1.5\n\n" + _PATCH_1_1_8_CHANGELOG_BODY,
        "LITE_2.0.0": "# SceneryX — Release LITE_2.0.0\n\n" + _PATCH_1_2_0_CHANGELOG_BODY,
        "LITE_2.0.1": "# SceneryX — Patch LITE_2.0.1\n\n" + _PATCH_2_0_1_CHANGELOG_BODY,
    }

    DEFAULT_PATCH_CHANGELOGS_FR = {
        "PRO_1.1.1": "# SceneryX — Patch PRO_1.1.1\n\n" + _PATCH_1_1_6_CHANGELOG_BODY_FR,
        "PRO_1.1.2": "# SceneryX — Patch PRO_1.1.2\n\n" + _PATCH_1_1_6_CHANGELOG_BODY_FR,
        "PRO_1.1.3": "# SceneryX — Patch PRO_1.1.3\n\n" + _PATCH_1_1_6_CHANGELOG_BODY_FR,
        "PRO_1.1.4": "# SceneryX — Patch PRO_1.1.4\n\n" + _PATCH_1_1_6_CHANGELOG_BODY_FR,
        "PRO_1.1.5": "# SceneryX — Patch PRO_1.1.5\n\n" + _PATCH_1_1_6_CHANGELOG_BODY_FR,
        "PRO_1.1.6": "# SceneryX — Patch PRO_1.1.6\n\n" + _PATCH_1_1_6_CHANGELOG_BODY_FR,
        "PRO_1.1.7": "# SceneryX — Patch PRO_1.1.7\n\n" + _PATCH_1_1_7_CHANGELOG_BODY_FR,
        "PRO_1.1.8": "# SceneryX — Patch PRO_1.1.8\n\n" + _PATCH_1_1_8_CHANGELOG_BODY_FR,
        "PRO_1.2.0": "# SceneryX — Version PRO_1.2.0\n\n" + _PATCH_1_2_0_CHANGELOG_BODY_FR,
        "PRO_2.0.0": "# SceneryX — Version PRO_2.0.0\n\n" + _PATCH_1_2_0_CHANGELOG_BODY_FR,
        "PRO_2.0.1": "# SceneryX — Correctif PRO_2.0.1\n\n" + _PATCH_2_0_1_CHANGELOG_BODY_FR,
        "LITE_1.1.5": "# SceneryX — Patch LITE_1.1.5\n\n" + _PATCH_1_1_8_CHANGELOG_BODY_FR,
        "LITE_2.0.0": "# SceneryX — Version LITE_2.0.0\n\n" + _PATCH_1_2_0_CHANGELOG_BODY_FR,
        "LITE_2.0.1": "# SceneryX — Correctif LITE_2.0.1\n\n" + _PATCH_2_0_1_CHANGELOG_BODY_FR,
    }

    def _fetch_remote_text(self, url, timeout=3.5):
        try:
            sep = "&" if "?" in url else "?"
            bust_url = f"{url}{sep}t={int(time.time())}"
            req = urllib.request.Request(
                bust_url,
                headers={"User-Agent": "SceneryX-Updater/1.1", "Cache-Control": "no-cache"}
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                if resp.status == 200:
                    return resp.read().decode("utf-8-sig", errors="replace")
        except Exception:
            pass
        return None

    def _get_patch_changelog_markdown(self, version_tag, readme_url=None, lang=None):
        if not version_tag:
            return ""
        norm_tag = self._normalize_version_tag(version_tag)
        if not lang:
            try:
                lang = str(get_settings().get("language", "en")).strip().lower()
            except Exception:
                lang = "en"
        is_fr = str(lang).strip().lower().startswith("fr")

        if is_fr and norm_tag in self.DEFAULT_PATCH_CHANGELOGS_FR:
            return self.DEFAULT_PATCH_CHANGELOGS_FR[norm_tag]
        if (not is_fr) and norm_tag in self.DEFAULT_PATCH_CHANGELOGS:
            return self.DEFAULT_PATCH_CHANGELOGS[norm_tag]

        # Fetch version-specific README_FR.md or README.md from the Git Updates/patches branch for newer remote patches
        urls_to_try = []
        if is_fr:
            urls_to_try.append(f"{self.PATCHES_REPO_RAW_BASE}/patches/{norm_tag}/README_FR.md")
        if readme_url and f"/{norm_tag}/" in readme_url and not is_fr:
            urls_to_try.append(readme_url)
        urls_to_try.append(f"{self.PATCHES_REPO_RAW_BASE}/patches/{norm_tag}/README.md")
        for u in urls_to_try:
            txt = self._fetch_remote_text(u, timeout=4.0)
            if txt and len(txt.strip()) > 20 and "img.shields.io" not in txt and ("Patch" in txt or "What's New" in txt or "Nouveautés" in txt or norm_tag in txt):
                return re.sub(r'\bRC_v?', 'PRO_', txt.strip())

        if is_fr:
            return self.DEFAULT_PATCH_CHANGELOGS_FR.get(
                norm_tag,
                f"# SceneryX — Patch {norm_tag}\n\nLe patch **{norm_tag}** a été installé avec succès.\nTous vos paramètres utilisateur, profils personnalisés et configurations de scènes ont été préservés."
            )
        return self.DEFAULT_PATCH_CHANGELOGS.get(
            norm_tag,
            f"# SceneryX — Patch {norm_tag}\n\nPatch **{norm_tag}** has been successfully installed.\nAll your user settings, custom profiles, and scenery configurations have been preserved."
        )

    def check_available_patch(self):
        if IS_LITE:
            return json.dumps({"has_patch": False, "current_version": APP_VERSION, "is_lite": True}, ensure_ascii=False)
        try:
            current_ver = self._get_current_app_version()
            cur_tuple = self._parse_version_tuple(current_ver)
            if cur_tuple == (0, 0, 0):
                return json.dumps({"has_patch": False}, ensure_ascii=False)

            # Strictly check remote GitHub Updates/patches branch manifest
            raw_manifest = self._fetch_remote_text(self.PATCHES_MANIFEST_URL, timeout=5.0)
            if raw_manifest:
                try:
                    mdata = json.loads(raw_manifest)
                    try:
                        import smart_lod_policy
                        smart_lod_policy.set_remote_policy(mdata)
                    except Exception:
                        pass
                    rem_ver = self._normalize_version_tag(mdata.get("latest_version") or mdata.get("version"))
                    rem_tuple = self._parse_version_tuple(rem_ver)
                    if rem_ver and rem_tuple > cur_tuple:
                        # Security: only offer a patch whose installer can be verified (strict version tag,
                        # trusted Updates/patches URL, SHA-256 present for that version).
                        try:
                            release = updater_security.select_release(mdata, self._normalize_version_tag)
                        except updater_security.UpdateManifestError as man_err:
                            print(f"[Updater] Patch {rem_ver} not offered: {man_err}")
                            # Surface it in the UI instead of failing silently (an incomplete
                            # version.json on Updates/patches used to block every update unnoticed).
                            return json.dumps({
                                "has_patch": False,
                                "current_version": current_ver,
                                "update_check_error": f"Update {rem_ver} was announced but cannot be verified ({man_err}).",
                            }, ensure_ascii=False)
                        best_ver = release["version"]
                        download_url = release["download_url"]
                        readme_url = release["readme_url"]
                        user_lang = str(get_settings().get("language", "en")).strip().lower()
                        changelog_md = self._get_patch_changelog_markdown(best_ver, readme_url=readme_url, lang=user_lang)
                        return json.dumps({
                            "has_patch": True,
                            "language": user_lang,
                            "current_version": current_ver,
                            "patch_version": best_ver,
                            "installer_path": "",
                            "download_url": download_url,
                            "readme_url": readme_url,
                            "changelog_md": changelog_md,
                            "changelog_md_en": self._get_patch_changelog_markdown(best_ver, readme_url=readme_url, lang="en"),
                            "changelog_md_fr": self._get_patch_changelog_markdown(best_ver, readme_url=readme_url, lang="fr")
                        }, ensure_ascii=False)
                except Exception:
                    pass

            return json.dumps({"has_patch": False, "current_version": current_ver}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"has_patch": False, "error": str(e)}, ensure_ascii=False)

    def install_available_patch(self, installer_path=None, download_url=None, patch_version=None):
        # Security: the arguments are accepted for backward compatibility with the UI but IGNORED.
        # The installer to run is always re-derived from the remote manifest, then verified (SHA-256)
        # before being launched, so nothing coming from the web view can choose what gets executed.
        if IS_LITE:
            return json.dumps({"status": "locked", "is_lite": True, "message": "Automatic patch updates are only used in SceneryX Pro."}, ensure_ascii=False)
        part_exe = None
        try:
            current_ver = self._get_current_app_version()

            raw_manifest = self._fetch_remote_text(self.PATCHES_MANIFEST_URL, timeout=8.0)
            if not raw_manifest:
                return json.dumps({"status": "error", "message": "Update manifest unreachable (Updates/patches)."}, ensure_ascii=False)
            try:
                release = updater_security.select_release(json.loads(raw_manifest), self._normalize_version_tag)
            except (ValueError, updater_security.UpdateManifestError) as man_err:
                print(f"[Updater] Refusing to install: {man_err}")
                return json.dumps({"status": "error", "message": f"Update manifest rejected: {man_err}"}, ensure_ascii=False)

            patch_version = release["version"]
            download_url = release["download_url"]
            readme_url = release["readme_url"]
            expected_sha256 = release["sha256"]
            if not (self._parse_version_tuple(patch_version) > self._parse_version_tuple(current_ver)):
                return json.dumps({"status": "error", "message": "No newer patch available."}, ensure_ascii=False)

            updates_dir = os.path.join(USER_DATA_DIR, "updates")
            os.makedirs(updates_dir, exist_ok=True)
            ver_tag = patch_version
            target_exe = os.path.join(updates_dir, updater_security.installer_file_name(ver_tag))
            part_exe = target_exe + ".part"
            for stale in (part_exe, target_exe):
                if os.path.exists(stale):
                    try:
                        os.remove(stale)
                    except Exception as _sx_err:
                        sx_log.swallowed("main.install_available_patch", _sx_err)

            sep = "&" if "?" in download_url else "?"
            bust_dl_url = f"{download_url}{sep}t={int(time.time())}"
            req = urllib.request.Request(
                bust_dl_url,
                headers={"User-Agent": "SceneryX-Updater/1.1", "Cache-Control": "no-cache"}
            )
            with urllib.request.urlopen(req, timeout=180) as resp, open(part_exe, "wb") as out_f:
                while True:
                    chunk = resp.read(262144)
                    if not chunk:
                        break
                    out_f.write(chunk)
            if not (os.path.exists(part_exe) and os.path.getsize(part_exe) > 5 * 1024 * 1024):
                if os.path.exists(part_exe):
                    os.remove(part_exe)
                return json.dumps({"status": "error", "message": "Downloaded patch file from Git is incomplete or invalid."}, ensure_ascii=False)
            if not updater_security.file_matches_sha256(part_exe, expected_sha256):
                os.remove(part_exe)
                print(f"[Updater] SHA-256 mismatch for {ver_tag}: installer discarded")
                return json.dumps({"status": "error", "message": "Downloaded patch failed the SHA-256 integrity check and was discarded."}, ensure_ascii=False)
            os.replace(part_exe, target_exe)
            part_exe = None
            installer_path = target_exe

            # Persist pending changelog marker so the post-patch changelog modal opens right after restart
            try:
                ver_tag = patch_version
                changelog_md = self._get_patch_changelog_markdown(ver_tag, readme_url=readme_url)
                os.makedirs(USER_DATA_DIR, exist_ok=True)
                pending_path = os.path.join(USER_DATA_DIR, "pending_changelog.json")
                with open(pending_path, "w", encoding="utf-8") as pf:
                    json.dump({
                        "version": ver_tag,
                        "previous_version": current_ver,
                        "changelog_md": changelog_md
                    }, pf, indent=2, ensure_ascii=False)
                settings = get_settings()
                settings["pending_changelog_version"] = ver_tag
                save_settings(settings)
            except Exception as _sx_err:
                sx_log.swallowed("main.install_available_patch", _sx_err)

            import ctypes
            work_dir = os.path.dirname(os.path.abspath(installer_path))
            ret = ctypes.windll.shell32.ShellExecuteW(
                None,
                "open",
                str(installer_path),
                "/SILENT /AUTOPATCH",
                work_dir,
                1
            )
            if int(ret) <= 32:
                ret = ctypes.windll.shell32.ShellExecuteW(
                    None,
                    "runas",
                    str(installer_path),
                    "/SILENT /AUTOPATCH",
                    work_dir,
                    1
                )
            if int(ret) <= 32:
                return json.dumps({"status": "cancelled", "code": int(ret)}, ensure_ascii=False)

            self.exit_app(False)
            return json.dumps({"status": "ok"}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def check_post_patch_changelog(self):
        if IS_LITE:
            return json.dumps({"has_changelog": False, "version": APP_VERSION, "is_lite": True}, ensure_ascii=False)
        try:
            current_ver = self._get_current_app_version()
            cur_tuple = self._parse_version_tuple(current_ver)
            pending_path = os.path.join(USER_DATA_DIR, "pending_changelog.json")
            settings = get_settings()
            last_seen = settings.get("last_seen_version")
            pending_ver = settings.get("pending_changelog_version")

            cached_md = None
            has_pending_marker = False

            # 1. Check pending_changelog.json written by updater or Inno Setup
            if os.path.isfile(pending_path):
                try:
                    with open(pending_path, "r", encoding="utf-8", errors="ignore") as f:
                        pdata = json.load(f)
                    pver = self._normalize_version_tag(pdata.get("version"))
                    if not pver or pver == current_ver or self._parse_version_tuple(pver) == cur_tuple:
                        has_pending_marker = True
                        cached_md = pdata.get("changelog_md")
                except Exception:
                    has_pending_marker = True

            # 2. Check Windows Registry PendingChangelogVersion written by Inno Setup
            if not has_pending_marker:
                try:
                    import winreg
                    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
                        try:
                            with winreg.OpenKey(root, r"Software\SceneryX") as key:
                                val, _ = winreg.QueryValueEx(key, "PendingChangelogVersion")
                                if val and (self._normalize_version_tag(str(val).strip()) == current_ver or self._parse_version_tuple(val) == cur_tuple):
                                    has_pending_marker = True
                                    break
                        except Exception:
                            continue
                except Exception:
                    pass

            # 3. Check settings.json pending_changelog_version or version upgrade transition
            if not has_pending_marker:
                if pending_ver and (self._normalize_version_tag(pending_ver) == current_ver or self._parse_version_tuple(pending_ver) == cur_tuple):
                    has_pending_marker = True
                elif last_seen and self._parse_version_tuple(last_seen) > (0, 0, 0) and cur_tuple > self._parse_version_tuple(last_seen):
                    has_pending_marker = True
                elif bool(settings.get("disclaimer_accepted")) and last_seen != current_ver:
                    has_pending_marker = True

            # If this is the first launch of a brand-new base install (no marker and disclaimer not previously accepted), record last_seen_version
            if not has_pending_marker:
                if last_seen != current_ver:
                    settings["last_seen_version"] = current_ver
                    save_settings(settings)
                return json.dumps({"has_changelog": False, "version": current_ver}, ensure_ascii=False)

            user_lang = str(settings.get("language", "en")).strip().lower()
            changelog_md = self._get_patch_changelog_markdown(current_ver, lang=user_lang)
            if not changelog_md and cached_md:
                changelog_md = re.sub(r'\bRC_v?', 'PRO_', str(cached_md))

            return json.dumps({
                "has_changelog": True,
                "language": user_lang,
                "version": current_ver,
                "changelog_md": changelog_md,
                "changelog_md_en": self._get_patch_changelog_markdown(current_ver, lang="en"),
                "changelog_md_fr": self._get_patch_changelog_markdown(current_ver, lang="fr")
            }, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"has_changelog": False, "error": str(e)}, ensure_ascii=False)

    def acknowledge_post_patch_changelog(self):
        try:
            current_ver = self._get_current_app_version()
            pending_path = os.path.join(USER_DATA_DIR, "pending_changelog.json")
            if os.path.isfile(pending_path):
                try:
                    os.remove(pending_path)
                except Exception as _sx_err:
                    sx_log.swallowed("main.acknowledge_post_patch_changelog", _sx_err)

            try:
                import winreg
                for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
                    try:
                        with winreg.OpenKey(root, r"Software\SceneryX", 0, winreg.KEY_SET_VALUE) as key:
                            winreg.DeleteValue(key, "PendingChangelogVersion")
                    except Exception:
                        continue
            except Exception:
                pass

            settings = get_settings()
            settings["last_seen_version"] = current_ver
            if "pending_changelog_version" in settings:
                del settings["pending_changelog_version"]
            save_settings(settings)
            return json.dumps({"status": "ok"}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def get_live_blackbox_telemetry(self):
        try:
            telemetry = flight_perf_tracker.BLACKBOX.get_telemetry()
            return json.dumps(telemetry, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"error": str(e)}, ensure_ascii=False)

    def get_route_optimization_state(self):
        try:
            state = flight_perf_tracker.detect_route_optimization_state()
            return json.dumps(state, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"error": str(e)}, ensure_ascii=False)

    def list_flight_benchmarks(self):
        try:
            import flight_perf_tracker
            bench_dir = flight_perf_tracker.get_benchmarks_directory()
            if not os.path.exists(bench_dir):
                return json.dumps([], ensure_ascii=False)

            # Mini-Batch 16D: Non-destructively migrate any stranded reports from alt dirs & recover Report_*.csv orphans
            try:
                if hasattr(flight_perf_tracker, "migrate_stranded_benchmarks_to_canonical"):
                    flight_perf_tracker.migrate_stranded_benchmarks_to_canonical(bench_dir)
            except Exception as e:
                print(f"[Telemetry] Stranded benchmark migration notice: {e}")

            try:
                flight_perf_tracker.recover_orphan_benchmarks(bench_dir)
            except Exception as e:
                print(f"[Telemetry] Orphan check during list error: {e}")

            def _short_verdict_pill(a2):
                verdicts = (a2 or {}).get("verdicts") or []
                if verdicts:
                    v0 = verdicts[0]
                    code = str(v0.get("code") or "")
                    sev = str(v0.get("severity") or "MEDIUM").upper()
                    if code == "HEALTHY_LOCKED_NOMINAL":
                        return code, "LOCKED OK", "OPTIMAL"
                    if code == "GATE_COLLAPSE_VS_AIRBORNE":
                        hab = v0.get("historical_ab") or {}
                        if hab.get("has_comparative_ab") and hab.get("delta_gate_mt_ms") is not None:
                            return code, f"GATE CPU +{float(hab['delta_gate_mt_ms']):.0f}ms", sev
                        return code, "GATE CPU", sev
                    if code == "ARRIVAL_CPU_MAINTHREAD_DROP":
                        return code, "ARRIVAL CPU", sev
                    if code == "VRAM_SPILLOVER_UNISOLATED":
                        return code, "VRAM UNISOLATED", sev
                    if code == "VRAM_SPILLOVER_ISOLATED":
                        return code, "VRAM PEAK", sev
                    if code == "SMART_LOD_FG_MISMATCH":
                        return code, "LOD / FG", sev
                    if code == "STREAMING_IO_STUTTER":
                        return code, "I/O STUTTER", sev
                    return code, sev, sev
                return "", "READY", "OPTIMAL"

            files = []
            html_files = [f for f in os.listdir(bench_dir) if f.endswith('.html')]
            html_files.sort(key=lambda f: os.path.getmtime(os.path.join(bench_dir, f)), reverse=True)
            for f in html_files:
                full_p = os.path.join(bench_dir, f)
                stat = os.stat(full_p)
                entry = {
                    "filename": f,
                    "path": full_p,
                    "size_kb": round(stat.st_size / 1024, 1),
                    "mtime": datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M"),
                    "date": datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M"),
                    "dep": "",
                    "arr": "",
                    "route_label": "",
                    "aircraft": "",
                    "gate_base_fps": None,
                    "cruise_base_fps": None,
                    "primary_verdict_code": "",
                    "primary_verdict_label": "",
                    "primary_verdict_severity": "OPTIMAL",
                    "is_vr": False,
                    "isolation_mode": "",
                    "schema_version": "",
                }
                # Fast metadata enrichment from companion .json (no heavy CSV parsing on list)
                m_fn = re.match(r"^(?:Report|benchmark)_([A-Z0-9]+)_([A-Z0-9]+)_(.+?)_(\d{4}-\d{2}-\d{2})_(\d{2})-(\d{2})", f, re.I)
                if m_fn:
                    entry["dep"] = m_fn.group(1).upper()
                    entry["arr"] = m_fn.group(2).upper()
                    entry["aircraft"] = m_fn.group(3).replace("_", " ").strip()
                    entry["date"] = f"{m_fn.group(4)} {m_fn.group(5)}:{m_fn.group(6)}"
                    entry["route_label"] = f"{entry['dep']} -> {entry['arr']}" if entry["arr"] not in ("UNKNOWN", "ARR") else entry["dep"]

                json_p = os.path.splitext(full_p)[0] + ".json"
                if os.path.isfile(json_p):
                    try:
                        with open(json_p, "r", encoding="utf-8", errors="ignore") as jf:
                            jd = json.load(jf)
                        si = jd.get("session_info") or {}
                        a2 = jd.get("analysis_v2") or {}
                        if jd.get("aircraft_model"):
                            entry["aircraft"] = jd["aircraft_model"]
                        elif si.get("aircraft"):
                            entry["aircraft"] = si["aircraft"]
                        dep_j = (a2.get("route") or {}).get("dep") or si.get("dep") or entry["dep"]
                        arr_j = (a2.get("route") or {}).get("arr") or si.get("arr") or entry["arr"]
                        if dep_j:
                            entry["dep"] = str(dep_j).upper()
                            entry["arr"] = str(arr_j or "").upper()
                            entry["route_label"] = f"{entry['dep']} -> {entry['arr']}" if entry["arr"] not in ("", "UNKNOWN", "ARR") else entry["dep"]
                        if a2:
                            entry["schema_version"] = str(a2.get("schema_version") or "")
                            entry["is_vr"] = bool((a2.get("pacing_context") or {}).get("is_vr"))
                            entry["isolation_mode"] = str((a2.get("scenery_correlation") or {}).get("isolation_mode") or "")
                            phases_map = {p.get("phase_id"): p for p in (a2.get("phases") or []) if isinstance(p, dict)}
                            g_p = phases_map.get("GATE_APRON") if (phases_map.get("GATE_APRON") or {}).get("present") else phases_map.get("TAXI_OUT")
                            c_p = phases_map.get("CRUISE") if (phases_map.get("CRUISE") or {}).get("present") else phases_map.get("TAKEOFF_CLIMB")
                            if g_p and g_p.get("present"):
                                entry["gate_base_fps"] = g_p.get("base_fps_avg")
                            if c_p and c_p.get("present"):
                                entry["cruise_base_fps"] = c_p.get("base_fps_avg")
                            v_code, v_lbl, v_sev = _short_verdict_pill(a2)
                            entry["primary_verdict_code"] = v_code
                            entry["primary_verdict_label"] = v_lbl
                            entry["primary_verdict_severity"] = v_sev
                        else:
                            kpi = jd.get("kpi") or {}
                            if kpi.get("avg_base_fps") not in (None, "N/A"):
                                entry["gate_base_fps"] = kpi.get("avg_base_fps")
                            entry["primary_verdict_label"] = "LEGACY"
                            entry["primary_verdict_severity"] = "MEDIUM"
                    except Exception:
                        pass
                files.append(entry)
            return json.dumps(files, ensure_ascii=False)
        except Exception as e:
            return json.dumps([], ensure_ascii=False)

    def refresh_past_benchmark_reports(self):
        try:
            import flight_perf_tracker
            res = flight_perf_tracker.upgrade_all_existing_benchmarks()
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e), "upgraded_count": 0}, ensure_ascii=False)

    def get_community_ab_mods(self):
        try:
            import telemetry_radar
            msfs_on = telemetry_radar.is_msfs_running()
            mods = telemetry_radar.scan_all_heavy_community_mods_with_status()
            return json.dumps({"status": "ok", "msfs_running": msfs_on, "mods": mods}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "msfs_running": False, "mods": [], "message": str(e)}, ensure_ascii=False)

    def toggle_community_ab_mod(self, folder_path, enable):
        try:
            import telemetry_radar
            res = telemetry_radar.toggle_heavy_community_mod_quarantine(folder_path, enable=bool(enable))
            res["msfs_running"] = telemetry_radar.is_msfs_running()
            res["mods"] = telemetry_radar.scan_all_heavy_community_mods_with_status()
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def open_benchmark_report(self, filename_or_path):
        try:
            import flight_perf_tracker
            bench_dir = flight_perf_tracker.get_benchmarks_directory()
            if not os.path.isabs(filename_or_path):
                p = os.path.join(bench_dir, filename_or_path)
            else:
                p = filename_or_path
            if os.path.exists(p):
                flight_perf_tracker.repair_existing_html_report(p); webbrowser.open(f"file:///{os.path.abspath(p)}")
                return json.dumps({"status": "ok"})
            return json.dumps({"status": "error", "message": "File not found"})
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)})

    def get_flight_report_data(self, filename_or_path):
        try:
            import flight_perf_tracker
            data = flight_perf_tracker.load_report_payload(filename_or_path)
            return json.dumps(data, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def delete_flight_benchmark(self, filename):
        try:
            import flight_perf_tracker
            bench_dir = flight_perf_tracker.get_benchmarks_directory()
            if isinstance(filename, list):
                files_to_delete = filename
            else:
                files_to_delete = [x.strip() for x in str(filename).split(',') if x.strip()]

            deleted_count = 0
            for item in files_to_delete:
                safe_name = os.path.basename(item)
                html_p = os.path.join(bench_dir, safe_name)
                stem = os.path.splitext(safe_name)[0]
                csv_p = os.path.join(bench_dir, f"{stem}.csv")
                json_p = os.path.join(bench_dir, f"{stem}.json")

                file_deleted = False
                if os.path.exists(html_p):
                    try:
                        os.remove(html_p)
                        file_deleted = True
                    except Exception as _sx_err:
                        sx_log.swallowed("main.delete_flight_benchmark", _sx_err)
                if os.path.exists(csv_p):
                    try:
                        os.remove(csv_p)
                        file_deleted = True
                    except Exception as _sx_err:
                        sx_log.swallowed("main.delete_flight_benchmark", _sx_err)
                if os.path.exists(json_p):
                    try:
                        os.remove(json_p)
                        file_deleted = True
                    except Exception as _sx_err:
                        sx_log.swallowed("main.delete_flight_benchmark", _sx_err)
                if file_deleted:
                    deleted_count += 1

            if deleted_count > 0:
                return json.dumps({"status": "success", "deleted_count": deleted_count}, ensure_ascii=False)
            return json.dumps({"status": "error", "message": "No benchmark file deleted or found."}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def rename_flight_benchmark(self, old_filename, new_filename):
        try:
            import flight_perf_tracker
            bench_dir = flight_perf_tracker.get_benchmarks_directory()
            safe_old = os.path.basename(old_filename)
            clean_new = os.path.basename(new_filename.strip())
            if not clean_new:
                return json.dumps({"status": "error", "message": "New name cannot be empty."}, ensure_ascii=False)
            if not clean_new.lower().endswith('.html'):
                clean_new = f"{clean_new}.html"

            old_html_p = os.path.join(bench_dir, safe_old)
            new_html_p = os.path.join(bench_dir, clean_new)

            if not os.path.exists(old_html_p):
                return json.dumps({"status": "error", "message": "Original benchmark file not found."}, ensure_ascii=False)
            if os.path.exists(new_html_p) and old_html_p.lower() != new_html_p.lower():
                return json.dumps({"status": "error", "message": "A benchmark with this name already exists."}, ensure_ascii=False)

            os.rename(old_html_p, new_html_p)

            old_stem = os.path.splitext(safe_old)[0]
            new_stem = os.path.splitext(clean_new)[0]
            old_csv_p = os.path.join(bench_dir, f"{old_stem}.csv")
            new_csv_p = os.path.join(bench_dir, f"{new_stem}.csv")
            if os.path.exists(old_csv_p):
                try:
                    os.rename(old_csv_p, new_csv_p)
                except Exception as _sx_err:
                    sx_log.swallowed("main.rename_flight_benchmark", _sx_err)

            return json.dumps({"status": "success", "new_filename": clean_new}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    # ================= SMART LOD (DYNAMIC PERFORMANCE ENGINE) =================

    def get_smart_lod_status(self):
        try:
            import flight_lod_controller
            ctrl = flight_lod_controller.get_smart_lod_controller()
            return json.dumps(ctrl.get_status(), ensure_ascii=False)
        except Exception as e:
            return json.dumps({"error": str(e)}, ensure_ascii=False)

    def set_smart_lod_enabled(self, enabled, force_kill_autofps=False):
        if IS_LITE:
            return json.dumps({"success": False, "status": "locked", "is_lite": True, "error": "Smart LOD Governor is only available in SceneryX Pro."}, ensure_ascii=False)
        try:
            import flight_lod_controller
            ctrl = flight_lod_controller.get_smart_lod_controller()
            res = ctrl.set_enabled(bool(enabled), force_kill_autofps=bool(force_kill_autofps))
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"success": False, "error": str(e)}, ensure_ascii=False)

    def set_smart_lod_cloud_recovery(self, enabled):
        if IS_LITE:
            return json.dumps({"success": False, "status": "locked", "is_lite": True, "error": "Smart LOD Governor is only available in SceneryX Pro."}, ensure_ascii=False)
        try:
            import flight_lod_controller
            ctrl = flight_lod_controller.get_smart_lod_controller()
            res = ctrl.set_cloud_recovery(bool(enabled))
            return json.dumps({"success": res, "cloud_recovery": bool(enabled)}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"success": False, "error": str(e)}, ensure_ascii=False)

    def save_smart_lod_config(self, config_json_str):
        if IS_LITE:
            return json.dumps({"success": False, "status": "locked", "is_lite": True, "error": "Smart LOD Governor is only available in SceneryX Pro."}, ensure_ascii=False)
        try:
            import flight_lod_controller
            cfg = json.loads(config_json_str) if isinstance(config_json_str, str) else config_json_str
            ctrl = flight_lod_controller.get_smart_lod_controller()
            ok = ctrl.save_config(cfg)
            return json.dumps({"success": ok, "config": ctrl.get_config()}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"success": False, "error": str(e)}, ensure_ascii=False)

    def get_smart_lod_axis_state(self, mode="2D"):
        try:
            import flight_lod_controller
            st = flight_lod_controller.get_smart_lod_axis_state(mode)
            return json.dumps(st, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"error": str(e)}, ensure_ascii=False)

    def set_smart_lod_axis_state(self, mode, axis, enabled=None, target=None, altitude=None, base=None):
        if IS_LITE:
            return json.dumps({"status": "locked", "is_lite": True, "error": "Smart LOD Governor is only available in SceneryX Pro."}, ensure_ascii=False)
        try:
            import flight_lod_controller
            st = flight_lod_controller.set_smart_lod_axis_state(mode, axis, enabled=enabled, target=target, altitude=altitude, base=base)
            return json.dumps(st, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"error": str(e)}, ensure_ascii=False)

    def set_external_autofps(self, enabled):
        if IS_LITE:
            return json.dumps({"success": False, "status": "locked", "is_lite": True, "error": "External AutoFPS integration is only available in SceneryX Pro."}, ensure_ascii=False)
        try:
            import flight_lod_controller
            ok = flight_lod_controller.set_external_autofps(bool(enabled))
            return json.dumps({"success": ok}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"success": False, "error": str(e)}, ensure_ascii=False)

    def reset_smart_lod_to_profile(self, axis="all"):
        if IS_LITE:
            return json.dumps({"success": False, "status": "locked", "is_lite": True, "error": "Smart LOD Governor is only available in SceneryX Pro."}, ensure_ascii=False)
        try:
            import flight_lod_controller
            res = flight_lod_controller.reset_smart_lod_to_profile(axis)
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"success": False, "error": str(e)}, ensure_ascii=False)

    def kill_external_autofps(self):
        try:
            from flight_memory_engine import FlightMemoryEngine
            ok = FlightMemoryEngine.kill_autofps_process()
            return json.dumps({"success": ok}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"success": False, "error": str(e)}, ensure_ascii=False)

    def check_background_tools(self):
        try:
            from flight_memory_engine import FlightMemoryEngine
            from scanner import get_settings
            import flight_rig_optimizer
            
            af_running, af_pid = FlightMemoryEngine.is_autofps_running()
            ofxr_running, ofxr_pid = FlightMemoryEngine.is_ofxr_running()
            
            st = get_settings()
            remember = bool(st.get("background_tools_remembered", False))
            if remember and st.get("autofps_autokill", False) and af_running:
                FlightMemoryEngine.kill_autofps_process()
                af_running = False
                af_pid = None

            # Detect VR Headset refresh rate (Pimax, Meta, Index, etc.)
            det_vr = flight_rig_optimizer.detect_vr_headset()
            vr_hz = int(det_vr.get("refresh_rate_hz", 90)) if det_vr.get("detected") else 90

            fps_2x = max(20, vr_hz // 2)
            fps_3x = max(20, round(vr_hz / 3))
            is_3x_disabled = (fps_3x < 30) or (vr_hz <= 75)

            default_mode = "2X" if is_3x_disabled else "3X"
            ofxr_mode = str(st.get("ofxr_mode", default_mode if ofxr_running else "OFF")).upper()
            if ofxr_mode not in ["OFF", "2X", "3X"] or (is_3x_disabled and ofxr_mode == "3X"):
                ofxr_mode = default_mode if ofxr_running else "OFF"
                if is_3x_disabled and st.get("ofxr_mode") == "3X":
                    st["ofxr_mode"] = "2X"
                    st["ofxr_target_fps"] = fps_2x
                    save_settings(st)

            default_target = fps_2x if (is_3x_disabled or ofxr_mode == "2X") else fps_3x
            try:
                ofxr_target_fps = int(st.get("ofxr_target_fps", default_target))
                if is_3x_disabled and ofxr_target_fps < 30:
                    ofxr_target_fps = fps_2x
                    st["ofxr_target_fps"] = fps_2x
                    save_settings(st)
            except Exception:
                ofxr_target_fps = default_target

            ofxr_sync = bool(st.get("ofxr_sync_smart_lod", True))
            ext_af = bool(st.get("external_autofps", False))
            ofxr_inst = flight_rig_optimizer.detect_ofxr_installation()

            return json.dumps({
                "autofps_running": af_running,
                "autofps_pid": af_pid,
                "ofxr_running": ofxr_running,
                "ofxr_pid": ofxr_pid,
                "ofxr_installed": bool(ofxr_inst.get("installed")),
                "ofxr_exe_path": ofxr_inst.get("exe_path"),
                "remember_choice": remember,
                "ofxr_mode": ofxr_mode,
                "ofxr_target_fps": ofxr_target_fps,
                "ofxr_sync_smart_lod": ofxr_sync,
                "external_autofps": ext_af,
                "vr_hz": vr_hz,
                "fps_2x": fps_2x,
                "fps_3x": fps_3x
            }, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"error": str(e)}, ensure_ascii=False)

    def resolve_background_tools(self, action_json_str):
        try:
            from flight_memory_engine import FlightMemoryEngine
            import flight_lod_controller
            import flight_rig_optimizer
            from scanner import get_settings, save_settings

            payload = json.loads(action_json_str) if isinstance(action_json_str, str) else action_json_str
            st = get_settings()

            det_vr = flight_rig_optimizer.detect_vr_headset()
            vr_hz = int(det_vr.get("refresh_rate_hz", 90)) if det_vr.get("detected") else 90
            fps_2x = max(20, vr_hz // 2)
            fps_3x = max(20, round(vr_hz / 3))
            is_3x_disabled = (fps_3x < 30) or (vr_hz <= 75)

            remember = bool(payload.get("remember", False))
            af_action = payload.get("autofps_action", "ignore")
            if af_action == "kill":
                FlightMemoryEngine.kill_autofps_process()
                flight_lod_controller.set_external_autofps(False)
                st["autofps_autokill"] = remember
                st["background_tools_remembered"] = remember
                st["external_autofps"] = False
            elif af_action == "keep":
                flight_lod_controller.set_external_autofps(True)
                st["autofps_autokill"] = False
                st["background_tools_remembered"] = remember
                st["external_autofps"] = True

            if "ofxr_mode" in payload:
                mode = str(payload.get("ofxr_mode", "OFF")).upper()
                if mode in ["OFF", "2X", "3X"]:
                    if is_3x_disabled and mode == "3X":
                        mode = "2X"
                    st["ofxr_mode"] = mode

            if "ofxr_target_fps" in payload:
                try:
                    fps = int(payload.get("ofxr_target_fps", 36))
                    if is_3x_disabled and fps < 30:
                        fps = fps_2x
                    st["ofxr_target_fps"] = fps
                except Exception:
                    pass

            if "ofxr_sync_smart_lod" in payload:
                sync = bool(payload.get("ofxr_sync_smart_lod", True))
                st["ofxr_sync_smart_lod"] = sync

            # Automatically sync Max Frame Rate (VR) in UserCfg.opt with OFXR target
            if st.get("ofxr_mode") in ["2X", "3X"]:
                fps = int(st.get("ofxr_target_fps", 36))
                path = flight_rig_optimizer.get_user_cfg_path()
                if path and os.path.exists(path):
                    try:
                        with open(path, 'r', encoding='utf-8', errors='ignore') as f:
                            content = f.read()
                        current_fps_vr = flight_rig_optimizer.get_block_val(r'TargetFrameRateVR\s+(\d+)', content, '0')
                        if current_fps_vr and current_fps_vr not in ['0', str(fps)]:
                            if not st.get("ofxr_prev_max_frame_rate"):
                                st["ofxr_prev_max_frame_rate"] = current_fps_vr
                    except Exception:
                        pass
                flight_rig_optimizer.update_msfs_user_cfg_setting("VR", "max_frame_rate", str(fps), path, create_backup=False)

                if st.get("ofxr_sync_smart_lod", True):
                    flight_lod_controller.set_vr_target_fps(fps)

            st["background_tools_remembered"] = remember

            save_settings(st)
            return json.dumps({"success": True, "settings": st}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"success": False, "error": str(e)}, ensure_ascii=False)

    def save_ofxr_settings(self, mode, target_fps, sync_smart_lod):
        try:
            from scanner import get_settings, save_settings
            import flight_lod_controller
            import flight_rig_optimizer
            import os
            st = get_settings()

            det_vr = flight_rig_optimizer.detect_vr_headset()
            vr_hz = int(det_vr.get("refresh_rate_hz", 90)) if det_vr.get("detected") else 90
            fps_2x = max(20, vr_hz // 2)
            fps_3x = max(20, round(vr_hz / 3))
            is_3x_disabled = (fps_3x < 30) or (vr_hz <= 75)

            mode_str = str(mode).upper().strip()
            if mode_str in ["OFF", "2X", "3X"]:
                if is_3x_disabled and mode_str == "3X":
                    mode_str = "2X"
                st["ofxr_mode"] = mode_str

            try:
                fps = int(target_fps)
                if is_3x_disabled and fps < 30:
                    fps = fps_2x
                st["ofxr_target_fps"] = fps
            except Exception:
                fps = fps_2x if is_3x_disabled else 36

            sync_bool = bool(sync_smart_lod)
            st["ofxr_sync_smart_lod"] = sync_bool

            path = flight_rig_optimizer.get_user_cfg_path()
            restored_fps = None

            if mode_str in ["2X", "3X"]:
                # 1. Capture current UserCfg.opt TargetFrameRateVR before changing, if not already saved
                if path and os.path.exists(path):
                    try:
                        with open(path, 'r', encoding='utf-8', errors='ignore') as f:
                            content = f.read()
                        current_fps_vr = flight_rig_optimizer.get_block_val(r'TargetFrameRateVR\s+(\d+)', content, '0')
                        if current_fps_vr and current_fps_vr not in ['0', str(fps)]:
                            if not st.get("ofxr_prev_max_frame_rate"):
                                st["ofxr_prev_max_frame_rate"] = current_fps_vr
                    except Exception:
                        pass

                # 2. Automatically update TargetFrameRateVR in UserCfg.opt to match OFXR base target
                flight_rig_optimizer.update_msfs_user_cfg_setting("VR", "max_frame_rate", str(fps), path, create_backup=False)

                # 3. If synced, update Smart LOD target
                if sync_bool:
                    flight_lod_controller.set_vr_target_fps(fps)

            elif mode_str == "OFF":
                # Revert max frame rate back to previous value
                prev_fps = st.get("ofxr_prev_max_frame_rate")
                if not prev_fps:
                    det = flight_rig_optimizer.detect_vr_headset()
                    hz = int(det.get("refresh_rate_hz", 90)) if det.get("detected") else 90
                    prev_fps = str(max(30, hz // 2))

                flight_rig_optimizer.update_msfs_user_cfg_setting("VR", "max_frame_rate", str(prev_fps), path, create_backup=False)
                restored_fps = prev_fps
                st.pop("ofxr_prev_max_frame_rate", None)

                try:
                    flight_lod_controller.set_vr_target_fps(int(prev_fps))
                except Exception:
                    pass

            save_settings(st)
            return json.dumps({
                "status": "ok",
                "ofxr_mode": mode_str,
                "ofxr_target_fps": fps,
                "ofxr_sync_smart_lod": sync_bool,
                "restored_fps": restored_fps
            }, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def launch_ofxr_bridge(self):
        try:
            import flight_rig_optimizer
            res = flight_rig_optimizer.launch_ofxr_bridge()
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def get_smart_lod_profiles(self):
        try:
            import flight_lod_controller
            profiles = flight_lod_controller.get_smart_lod_profiles()
            return json.dumps(profiles, ensure_ascii=False)
        except Exception as e:
            return json.dumps([], ensure_ascii=False)

    def save_smart_lod_profile(self, profile_name, config_json_str, overwrite_id=None):
        try:
            import flight_lod_controller
            cfg = json.loads(config_json_str) if isinstance(config_json_str, str) else config_json_str
            res = flight_lod_controller.save_smart_lod_profile(profile_name, cfg, overwrite_id=overwrite_id)
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def check_smart_lod_profile_changes(self, profile_id, current_config_json_str):
        try:
            import flight_lod_controller
            cfg = json.loads(current_config_json_str) if isinstance(current_config_json_str, str) else current_config_json_str
            res = flight_lod_controller.check_smart_lod_profile_changes(profile_id, cfg)
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def rename_smart_lod_profile(self, profile_id, new_name):
        try:
            import flight_lod_controller
            res = flight_lod_controller.rename_smart_lod_profile(profile_id, new_name)
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def activate_smart_lod_profile(self, profile_id):
        try:
            import flight_lod_controller
            res = flight_lod_controller.activate_smart_lod_profile(profile_id)
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def delete_smart_lod_profile(self, profile_id):
        try:
            import flight_lod_controller
            res = flight_lod_controller.delete_smart_lod_profile(profile_id)
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    # ================= MSFS IN-GAME TOOLBAR PANEL MANAGEMENT =================

    def _get_all_community_paths(self):
        paths = []
        try:
            settings = get_settings()
            for sp in settings.get("scan_paths", []):
                if not isinstance(sp, dict) or not sp.get("enabled", True):
                    continue
                p = sp.get("path", "")
                if "community" in p.lower() and os.path.exists(p) and p not in paths:
                    paths.append(p)
        except Exception:
            pass
        return paths

    def _partition_community_paths_for_panel(self):
        """
        Ensures a single VFS installation of sceneryx-ingame-panel per MSFS Packages root:
        when both Community and Community2024 coexist under the same MSFS 2024 Packages directory,
        install strictly into Community (matching BeyondATC, SimBrief, Navigraph, GSX) and mark
        Community2024 as a duplicate to purge so MSFS never registers PANEL_SCENERYX twice.
        """
        all_paths = self._get_all_community_paths()
        groups = {}
        for p in all_paths:
            norm_p = os.path.normpath(p)
            parent_key = os.path.normcase(os.path.dirname(norm_p))
            groups.setdefault(parent_key, []).append(norm_p)
        install_paths = []
        purge_paths = []
        for grp in groups.values():
            std_comm = [p for p in grp if os.path.basename(p).lower() == "community"]
            comm24 = [p for p in grp if os.path.basename(p).lower() == "community2024"]
            others = [p for p in grp if p not in std_comm and p not in comm24]
            if std_comm:
                install_paths.append(std_comm[0])
                purge_paths.extend(comm24)
            elif comm24:
                install_paths.append(comm24[0])
            for op in others:
                if op not in install_paths:
                    install_paths.append(op)
        has_fs20 = any(os.path.basename(p).lower() != "community2024" for p in install_paths)
        has_fs24_only = any(os.path.basename(p).lower() == "community2024" for p in install_paths)
        return install_paths, purge_paths, has_fs20, has_fs24_only

    def _sync_panel_content_xml(self, has_fs20=True, has_fs24_only=False):
        for p in get_content_xml_paths():
            if os.path.exists(p):
                try:
                    with open(p, "r", encoding="utf-8-sig", errors="ignore") as f:
                        cxml = f.read()
                    cxml_new = re.sub(r'\s*<Package name="[^"]*wildbill75-sceneryx"[^>]*/>', '', cxml)
                    # MSFS 2020 loads Community\sceneryx-ingame-panel directly without communityfs20-/Activated entries
                    if not is_content_xml_2020(p):
                        if not has_fs24_only:
                            cxml_new = re.sub(r'\s*<Package name="communityfs24-sceneryx-ingame-panel"[^>]*/>', '', cxml_new)
                        needed = []
                        if has_fs20:
                            needed.append("communityfs20-sceneryx-ingame-panel")
                        if has_fs24_only:
                            needed.append("communityfs24-sceneryx-ingame-panel")
                        for pk in needed:
                            if f'<Package name="{pk}"' not in cxml_new and '</Packages>' in cxml_new:
                                cxml_new = cxml_new.replace('</Packages>', f'\t<Package name="{pk}" active="Activated" />\n</Packages>')
                    if cxml_new != cxml:
                        with open(p, "w", encoding="utf-8") as f:
                            f.write(cxml_new)
                except Exception as _sx_err:
                    sx_log.swallowed("main._sync_panel_content_xml", _sx_err)

    def _get_primary_community_path(self):
        install_paths, _, _, _ = self._partition_community_paths_for_panel()
        if install_paths:
            return install_paths[0]
        all_paths = self._get_all_community_paths()
        return all_paths[0] if all_paths else None

    def get_ingame_panel_status(self):
        if IS_LITE:
            return json.dumps({"available": False, "installed": False, "is_lite": True, "message": "PRO Edition feature."}, ensure_ascii=False)
        try:
            all_paths = self._get_all_community_paths()
            if not all_paths:
                return json.dumps({"available": False, "installed": False, "message": "Community folder not detected."})
            primary = self._get_primary_community_path()
            target_dir = os.path.join(primary, "sceneryx-ingame-panel")
            legacy_dir = os.path.join(primary, "wildbill75-sceneryx")
            if os.path.exists(os.path.join(legacy_dir, "manifest.json")) and not os.path.exists(os.path.join(target_dir, "manifest.json")):
                self._auto_sync_installed_ingame_panel()
            installed = os.path.exists(os.path.join(target_dir, "manifest.json"))
            return json.dumps({
                "available": True,
                "installed": installed,
                "path": target_dir,
                "community": primary
            }, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"available": False, "installed": False, "error": str(e)}, ensure_ascii=False)

    def install_ingame_panel(self):
        if IS_LITE:
            return json.dumps({"success": False, "status": "locked", "is_lite": True, "message": "The MSFS In-Game Toolbar Panel is only available in SceneryX Pro."}, ensure_ascii=False)
        try:
            import shutil
            install_paths, purge_paths, has_fs20, has_fs24_only = self._partition_community_paths_for_panel()
            if not install_paths:
                return json.dumps({"success": False, "message": "Community folder not detected."})
            
            # Locate sceneryx-ingame-panel source folder
            base_dir = getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(__file__)))
            src_dir = os.path.join(base_dir, "sceneryx-ingame-panel")
            if not os.path.exists(src_dir):
                src_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sceneryx-ingame-panel")
            if not os.path.exists(src_dir):
                src_dir = os.path.join(os.getcwd(), "sceneryx-ingame-panel")
            
            if not os.path.exists(src_dir):
                return json.dumps({"success": False, "message": f"Source folder not found: {src_dir}"})
            
            # Purge any duplicate Community2024 copy sharing the same MSFS Packages root
            for dup_root in purge_paths:
                for dup_name in ("sceneryx-ingame-panel", "wildbill75-sceneryx"):
                    dup_dir = os.path.join(dup_root, dup_name)
                    if os.path.exists(dup_dir):
                        try:
                            shutil.rmtree(dup_dir)
                        except Exception as _sx_err:
                            sx_log.swallowed("main.install_ingame_panel", _sx_err)

            targets = ["sceneryx-ingame-panel"]
            src_manifest_path = os.path.join(src_dir, "manifest.json")
            src_ver_tuple = (0, 0, 0)
            if os.path.exists(src_manifest_path):
                try:
                    with open(src_manifest_path, "r", encoding="utf-8") as mf:
                        src_ver_tuple = self._parse_version_tuple(json.load(mf).get("package_version", ""))
                except Exception:
                    pass

            for c_path in install_paths:
                # Clean up legacy wildbill75-sceneryx folder if present
                old_legacy = os.path.join(c_path, "wildbill75-sceneryx")
                if os.path.exists(old_legacy):
                    try:
                        shutil.rmtree(old_legacy)
                    except Exception as _sx_err:
                        sx_log.swallowed("main.install_ingame_panel", _sx_err)
                for tname in targets:
                    target_dir = os.path.join(c_path, tname)
                    target_manifest_path = os.path.join(target_dir, "manifest.json")
                    if os.path.exists(target_manifest_path) and src_ver_tuple > (0, 0, 0):
                        try:
                            with open(target_manifest_path, "r", encoding="utf-8") as tmf:
                                dst_ver_tuple = self._parse_version_tuple(json.load(tmf).get("package_version", ""))
                            if dst_ver_tuple > src_ver_tuple:
                                continue
                        except Exception:
                            pass
                    package_fs.replace_owned_dir(src_dir, target_dir)

            # Ensure clean single-VFS Content.xml activation
            self._sync_panel_content_xml(has_fs20=has_fs20, has_fs24_only=has_fs24_only)

            return json.dumps({"success": True, "message": "In-Game Panel installed successfully in Community folder!"})
        except Exception as e:
            return json.dumps({"success": False, "message": str(e)})

    def uninstall_ingame_panel(self):
        try:
            import shutil
            all_paths = self._get_all_community_paths()
            if not all_paths:
                return json.dumps({"success": False, "message": "Community folder not detected."})
            targets = ["sceneryx-ingame-panel", "wildbill75-sceneryx"]
            for c_path in all_paths:
                for tname in targets:
                    target_dir = os.path.join(c_path, tname)
                    if os.path.exists(target_dir):
                        shutil.rmtree(target_dir)
            return json.dumps({"success": True, "message": "In-Game Panel uninstalled from Community."})
        except Exception as e:
            return json.dumps({"success": False, "message": str(e)})

    # ==========================================================================
    # SCENERY X v2.0.0 — "MY HANGAR" AIRCRAFT & LIVERY SCANNER API
    # ==========================================================================
    def get_hangar_state(self, force_rescan=False):
        try:
            now_ts = time.time()
            if not force_rescan and Api._HANGAR_JSON_CACHE and (now_ts - Api._HANGAR_JSON_CACHE_TS) < 120.0:
                return Api._HANGAR_JSON_CACHE
            state = hangar_scanner.get_or_scan_hangar_state(
                force_rescan=bool(force_rescan),
                check_disk=bool(force_rescan or Api._HANGAR_JSON_CACHE is None),
            )
            state["is_lite"] = IS_LITE
            payload = json.dumps(state, ensure_ascii=False)
            with Api._CACHE_LOCK:
                Api._HANGAR_STATE_OBJ_CACHE = state
                Api._HANGAR_JSON_CACHE = payload
                Api._HANGAR_JSON_CACHE_TS = now_ts
            return payload
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def rescan_hangar(self):
        try:
            state = hangar_scanner.scan_hangar_packages()
            state["is_lite"] = IS_LITE
            payload = json.dumps(state, ensure_ascii=False)
            Api._invalidate_hangar_caches(state, payload)
            return payload
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def save_hangar_preferences(self, payload):
        try:
            if IS_LITE:
                return json.dumps({"status": "locked", "is_lite": True, "message": "My Hangar customization is only available in SceneryX Pro."})
            data = json.loads(payload) if isinstance(payload, str) else (payload or {})
            state = hangar_scanner.save_hangar_preferences(data)
            state["is_lite"] = IS_LITE
            out = json.dumps(state, ensure_ascii=False)
            Api._invalidate_hangar_caches(state, out)
            return out
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def toggle_hangar_favorite_aircraft(self, aircraft_id):
        try:
            if IS_LITE:
                return json.dumps({"status": "locked", "is_lite": True, "message": "My Hangar customization is only available in SceneryX Pro."})
            ac_id = str(aircraft_id or "").strip()
            current_state = Api._HANGAR_STATE_OBJ_CACHE or hangar_scanner.get_or_scan_hangar_state(force_rescan=False, check_disk=False)
            fav_ids = [a["id"] for a in current_state.get("aircraft", []) if a.get("is_favorite")]
            if ac_id in fav_ids:
                fav_ids = [x for x in fav_ids if x != ac_id]
            else:
                fav_ids.append(ac_id)
            state = hangar_scanner.save_hangar_preferences({"favorite_aircraft_ids": fav_ids})
            state["is_lite"] = IS_LITE
            out = json.dumps(state, ensure_ascii=False)
            Api._invalidate_hangar_caches(state, out)
            return out
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def toggle_hangar_installed_aircraft(self, aircraft_id):
        try:
            if IS_LITE:
                return json.dumps({"status": "locked", "is_lite": True, "message": "My Hangar customization is only available in SceneryX Pro."})
            state = hangar_scanner.set_hangar_aircraft_hidden(aircraft_id, hidden=None)
            state["is_lite"] = IS_LITE
            out = json.dumps(state, ensure_ascii=False)
            Api._invalidate_hangar_caches(state, out)
            return out
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def set_hangar_aircraft_hidden(self, aircraft_id, hidden=True):
        """Moves an installed aircraft to HIDDEN (hidden=True) or restores it to ACTIVE HANGAR (hidden=False)."""
        try:
            if IS_LITE:
                return json.dumps({"status": "locked", "is_lite": True, "message": "My Hangar customization is only available in SceneryX Pro."})
            state = hangar_scanner.set_hangar_aircraft_hidden(aircraft_id, hidden=bool(hidden))
            state["is_lite"] = IS_LITE
            out = json.dumps(state, ensure_ascii=False)
            Api._invalidate_hangar_caches(state, out)
            return out
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def add_hangar_manual_livery(self, aircraft_id, airline_icao, registration=""):
        try:
            if IS_LITE:
                return json.dumps({"status": "locked", "is_lite": True, "message": "My Hangar customization is only available in SceneryX Pro."})
            ac_id = str(aircraft_id or "").strip()
            al_icao = str(airline_icao or "").strip().upper()
            reg = str(registration or "").strip().upper()
            if not ac_id or not al_icao:
                return json.dumps({"status": "error", "message": "Aircraft and Airline are required."})
            prefs = hangar_scanner.get_hangar_preferences()
            man_livs = list(prefs.get("manual_liveries", []))
            exists = any(
                m.get("aircraft_id") == ac_id and m.get("airline_icao") == al_icao and (m.get("registration", "") == reg)
                for m in man_livs if isinstance(m, dict)
            )
            if not exists:
                man_livs.append({
                    "aircraft_id": ac_id,
                    "airline_icao": al_icao,
                    "registration": reg,
                })
            state = hangar_scanner.save_hangar_preferences({"manual_liveries": man_livs})
            state["is_lite"] = IS_LITE
            out = json.dumps(state, ensure_ascii=False)
            Api._invalidate_hangar_caches(state, out)
            return out
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def remove_hangar_manual_livery(self, aircraft_id, airline_icao, registration=""):
        try:
            if IS_LITE:
                return json.dumps({"status": "locked", "is_lite": True, "message": "My Hangar customization is only available in SceneryX Pro."})
            ac_id = str(aircraft_id or "").strip()
            al_icao = str(airline_icao or "").strip().upper()
            reg = str(registration or "").strip().upper()
            prefs = hangar_scanner.get_hangar_preferences()
            man_livs = [
                m for m in prefs.get("manual_liveries", [])
                if not (
                    isinstance(m, dict)
                    and m.get("aircraft_id") == ac_id
                    and m.get("airline_icao") == al_icao
                    and (not reg or m.get("registration", "") == reg)
                )
            ]
            state = hangar_scanner.save_hangar_preferences({"manual_liveries": man_livs})
            state["is_lite"] = IS_LITE
            out = json.dumps(state, ensure_ascii=False)
            Api._invalidate_hangar_caches(state, out)
            return out
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def toggle_hangar_livery(self, aircraft_id, airline_icao, livery_key=""):
        try:
            if IS_LITE:
                return json.dumps({"status": "locked", "is_lite": True, "message": "My Hangar customization is only available in SceneryX Pro."})
            state = hangar_scanner.toggle_hangar_livery(aircraft_id, airline_icao, livery_key=livery_key)
            state["is_lite"] = IS_LITE
            out = json.dumps(state, ensure_ascii=False)
            Api._invalidate_hangar_caches(state, out)
            return out
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def set_hangar_simbrief_airframe(self, aircraft_id, airframe_id=""):
        """Saves a custom or preset SimBrief Airframe ID for an installed addon aircraft."""
        try:
            if IS_LITE:
                return json.dumps({"status": "locked", "is_lite": True, "message": "My Hangar customization is only available in SceneryX Pro."})
            state = hangar_scanner.set_hangar_simbrief_airframe(aircraft_id, airframe_id)
            state["is_lite"] = IS_LITE
            out = json.dumps(state, ensure_ascii=False)
            Api._invalidate_hangar_caches(state, out)
            return out
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def add_hangar_custom_aircraft(self, payload):
        """Adds or updates a user-defined custom aircraft in My Hangar (manual or SimBrief fallback)."""
        try:
            if IS_LITE:
                return json.dumps({"status": "locked", "is_lite": True, "message": "My Hangar customization is only available in SceneryX Pro."})
            data = json.loads(payload) if isinstance(payload, str) else (payload or {})
            state = hangar_scanner.add_custom_hangar_aircraft(data)
            state["is_lite"] = IS_LITE
            out = json.dumps(state, ensure_ascii=False)
            Api._invalidate_hangar_caches(state, out)
            return out
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def remove_hangar_custom_aircraft(self, aircraft_id):
        """Deletes a user-defined custom aircraft from My Hangar."""
        try:
            if IS_LITE:
                return json.dumps({"status": "locked", "is_lite": True, "message": "My Hangar customization is only available in SceneryX Pro."})
            state = hangar_scanner.remove_custom_hangar_aircraft(aircraft_id)
            state["is_lite"] = IS_LITE
            out = json.dumps(state, ensure_ascii=False)
            Api._invalidate_hangar_caches(state, out)
            return out
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def import_simbrief_airframe_to_hangar(self, airframe_id):
        """Creates an active Hangar aircraft directly from a synced SimBrief Saved Airframe."""
        try:
            if IS_LITE:
                return json.dumps({"status": "locked", "is_lite": True, "message": "My Hangar customization is only available in SceneryX Pro."})
            state = hangar_scanner.import_simbrief_airframe_to_hangar(airframe_id)
            state["is_lite"] = IS_LITE
            out = json.dumps(state, ensure_ascii=False)
            Api._invalidate_hangar_caches(state, out)
            return out
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def get_synced_simbrief_airframes(self):
        """Returns locally cached personal SimBrief Saved Airframes."""
        try:
            items, synced_at = hangar_scanner.load_saved_simbrief_airframes()
            return json.dumps({
                "status": "ok",
                "count": len(items),
                "synced_at": synced_at,
                "airframes": items,
            }, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e), "airframes": []}, ensure_ascii=False)

    def save_synced_simbrief_airframes(self, payload_json, merge=True):
        """Persists personal SimBrief Saved Airframes and returns refreshed Hangar state."""
        try:
            if isinstance(payload_json, str):
                raw_items = json.loads(payload_json) if payload_json.strip() else []
            elif isinstance(payload_json, list):
                raw_items = payload_json
            elif isinstance(payload_json, dict):
                raw_items = payload_json.get("airframes") or []
            else:
                raw_items = []
            sync_res = hangar_scanner.save_synced_simbrief_airframes(raw_items, merge=bool(merge))
            state = hangar_scanner.get_or_scan_hangar_state(force_rescan=False)
            state["is_lite"] = IS_LITE
            state["sync_result"] = sync_res
            return json.dumps(state, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def open_simbrief_airframes_sync_window(self):
        """
        Opens the user's authenticated SimBrief Saved Airframes page (`dispatch.simbrief.com/airframes`)
        inside the compact centered popup and automatically captures all personal Saved Airframes.
        """
        if IS_LITE:
            return json.dumps({"status": "locked", "is_lite": True, "message": "My Hangar customization is only available in SceneryX Pro."})
        return self.open_embedded_simbrief(
            "https://dispatch.simbrief.com/airframes",
            "Saved Airframes",
            sync_only=True,
        )

    def get_simulator_environment(self):
        """Returns detected MSFS 2020 / MSFS 2024 editions and current active simulator workspace."""
        try:
            st = get_settings()
            summary = get_simulator_environment_summary(st)
            summary["status"] = "ok"
            return json.dumps(summary, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def auto_detect_sim_paths(self, sim_version=""):
        """Re-reads UserCfg.opt for the active (or requested) simulator and returns clean default scan paths."""
        try:
            st = get_settings()
            target_sim = str(sim_version or "").strip()
            if target_sim not in ("2020", "2024"):
                target_sim = get_active_sim(st)
            detected = auto_detect_default_paths(sim_version=target_sim)
            summary = get_simulator_environment_summary(st)
            return json.dumps({
                "status": "ok",
                "sim_version": target_sim,
                "paths": detected,
                "sim_env": summary,
            }, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def switch_active_simulator(self, sim_version):
        """
        Switches active simulator workspace ('2020' <-> '2024') cleanly without touching MSFS files on disk.
        Persists outgoing simulator caches/paths and restores (or scans) the target simulator workspace.
        """
        try:
            target = str(sim_version or "").strip()
            if target not in ("2020", "2024"):
                return json.dumps({"status": "error", "message": f"Invalid simulator version: {sim_version}"}, ensure_ascii=False)
            saved_st, cache_restored = switch_active_sim_workspace(target)
            global AIRPORTS_CACHE, _CACHED_CONTENT_XML_PATH, _CACHED_CONTENT_XML_SIM
            AIRPORTS_CACHE = None
            _CACHED_CONTENT_XML_PATH = None
            _CACHED_CONTENT_XML_SIM = None
            invalidate_content_xml_cache()
            Api._invalidate_scenery_caches()
            Api._invalidate_hangar_caches()

            airports_list = []
            if cache_restored and os.path.exists(OUTPUT_JSON_PATH):
                try:
                    with open(OUTPUT_JSON_PATH, 'r', encoding='utf-8') as f:
                        airports_list = json.load(f)
                except Exception:
                    airports_list = []
            if not airports_list:
                airports_list = run_scan()
                cache_restored = False
            AIRPORTS_CACHE = airports_list

            sim_env = get_simulator_environment_summary(saved_st)
            saved_out = dict(saved_st)
            saved_out["sim_env"] = sim_env
            return json.dumps({
                "status": "ok",
                "active_sim": target,
                "cache_restored": bool(cache_restored),
                "airports_count": len(airports_list),
                "settings": saved_out,
                "sim_env": sim_env,
            }, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def get_msfs_launch_info(self):
        """Returns detected MSFS 2024 / MSFS 2020 installation info, active workspace, and current running state."""
        try:
            sim_running = bool(self._is_sim_running_guard())
            st = get_settings()
            active_sim = get_active_sim(st)
            sim_env = get_simulator_environment_summary(st)
            editions = msfs_lifecycle.detect_installed_msfs_editions(
                scan_paths=st.get("scan_paths", []),
                active_sim=active_sim,
            )
            primary = editions[0] if editions else None
            gf_state = gatefinder_bridge.get_gatefinder_state(st)
            return json.dumps({
                "status": "ok",
                "is_sim_running": sim_running,
                "active_sim": active_sim,
                "running_sim": sim_env.get("running_sim"),
                "running_mismatch": bool(sim_env.get("running_mismatch", False)),
                "is_dual_sim": bool(sim_env.get("is_dual_sim", False)),
                "detected_versions": sim_env.get("detected_versions") or [],
                "detected": bool(primary),
                "primary": primary,
                "editions": editions,
                "gatefinder": gf_state,
            }, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "is_sim_running": False, "detected": False, "message": str(e)}, ensure_ascii=False)

    def launch_msfs_simulator(self, preferred_key=""):
        """
        Safely launches the user's detected MSFS 2024 / MSFS 2020 simulator with `-FastLaunch`
        (after scenery isolation is applied). Never passes any `.flt` tarmac-spawn argument.
        Optionally launches GateFinder alongside MSFS when `auto_launch_gatefinder_with_msfs` is enabled.
        """
        try:
            if IS_LITE:
                return json.dumps({"status": "locked", "is_lite": True, "message": "1-Click Optimize & Launch MSFS is only available in SceneryX Pro."})
            st = get_settings()
            active_sim = get_active_sim(st)
            res = msfs_lifecycle.launch_msfs_simulator_fast(
                is_sim_running_fn=self._is_sim_running_guard,
                scan_paths=st.get("scan_paths", []),
                preferred_key=str(preferred_key or "").strip(),
                active_sim=active_sim,
            )
            if isinstance(res, dict) and res.get("status") in ("ok", "already_running"):
                if bool(st.get("auto_launch_gatefinder_with_msfs", False)):
                    try:
                        gf_res = gatefinder_bridge.launch_gatefinder(
                            custom_path=str(st.get("gatefinder_exe_path") or "").strip()
                        )
                        res["gatefinder_launch"] = gf_res
                    except Exception as gf_err:
                        res["gatefinder_launch"] = {"status": "error", "message": str(gf_err)}
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    # ==========================================================================
    # PHASE 4: GATEFINDER AUTO-DETECT & LAUNCH BRIDGE API
    # ==========================================================================
    def get_gatefinder_status(self, fast_only=False):
        """Returns local GateFinder.exe detection state, path, and running status (fast_only skips disk/registry discovery)."""
        try:
            st = get_settings()
            if fast_only:
                custom_path = str(st.get("gatefinder_exe_path") or "").strip() if isinstance(st, dict) else ""
                return json.dumps({
                    "status": "ok",
                    "is_running": bool(gatefinder_bridge.is_gatefinder_running(custom_path)),
                }, ensure_ascii=False)
            gf_state = gatefinder_bridge.get_gatefinder_state(st)
            return json.dumps(gf_state, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "detected": False, "is_running": False, "message": str(e)}, ensure_ascii=False)

    def launch_gatefinder_app(self):
        """Launches GateFinder.exe cleanly if detected and not already running in processes."""
        try:
            st = get_settings()
            res = gatefinder_bridge.launch_gatefinder(
                custom_path=str(st.get("gatefinder_exe_path") or "").strip()
            )
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "launched": False, "message": str(e)}, ensure_ascii=False)

    def browse_gatefinder_exe(self):
        """Lets the user locate GateFinder.exe once if placed in a custom folder and persists the path."""
        try:
            if not webview.windows:
                return json.dumps({"status": "error", "message": "Main window unavailable."})
            win = webview.windows[0]
            st = get_settings()
            curr_custom = str(st.get("gatefinder_exe_path") or "").strip()
            init_dir = os.path.dirname(curr_custom) if curr_custom and os.path.isdir(os.path.dirname(curr_custom)) else ""
            if not init_dir or not os.path.isdir(init_dir):
                init_dir = os.path.abspath(os.path.expanduser("~"))
            else:
                init_dir = os.path.abspath(init_dir)
            open_dlg_type = getattr(getattr(webview, "FileDialog", None), "OPEN", webview.OPEN_DIALOG)
            dlg_kwargs = {
                "allow_multiple": False,
                "directory": init_dir,
                "file_types": ("GateFinder Executable (*.exe)", "All files (*.*)"),
            }
            result = win.create_file_dialog(open_dlg_type, **dlg_kwargs)
            if not result or len(result) == 0:
                return json.dumps({"status": "cancelled"}, ensure_ascii=False)

            chosen = str((result[0] if isinstance(result, (list, tuple)) else result) or "").strip()
            if not gatefinder_bridge.is_valid_gatefinder_exe(chosen):
                return json.dumps({
                    "status": "invalid",
                    "message": "Selected file is not a valid GateFinder.exe application executable.",
                }, ensure_ascii=False)

            abs_chosen = os.path.abspath(chosen)
            updated = save_settings({"gatefinder_exe_path": abs_chosen}, partial=True)
            gf_state = gatefinder_bridge.get_gatefinder_state(updated)
            gf_state["settings"] = updated
            return json.dumps(gf_state, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def clear_gatefinder_custom_path(self):
        """Clears the manual GateFinder.exe path override and reverts to automatic local detection."""
        try:
            updated = save_settings({"gatefinder_exe_path": ""}, partial=True)
            gf_state = gatefinder_bridge.get_gatefinder_state(updated)
            gf_state["settings"] = updated
            return json.dumps(gf_state, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    # ==========================================================================
    # PHASE 2: ROUTE-AIRCRAFT MAPPING, UNVISITED TRACKER & LIVE WEATHER API
    # ==========================================================================
    def get_scenery_visits(self):
        """Returns the full dictionary of visited sceneries (visit_count, last_visited_at)."""
        try:
            visits = dispatch_engine.load_scenery_visits()
            return json.dumps({"status": "ok", "visits": visits}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def toggle_airport_visited(self, icao, visited=None):
        """Toggles or sets an airport's Visited / Unvisited status."""
        try:
            global AIRPORTS_CACHE
            res = dispatch_engine.set_airport_visited_state(icao, visited=visited)
            if res.get("status") == "ok" and isinstance(AIRPORTS_CACHE, list):
                target_ic = res.get("icao")
                for ap in AIRPORTS_CACHE:
                    if isinstance(ap, dict) and str(ap.get("icao") or "").strip().upper() == target_ic:
                        ap["visit_count"] = res.get("visit_count", 0)
                        ap["last_visited_at"] = res.get("last_visited_at")
                        break
            if res.get("status") == "ok":
                Api._invalidate_scenery_caches()
                Api._invalidate_logbook_caches()
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def record_route_visited(self, dep_icao, arr_icao, source="dispatch"):
        """Marks departure and arrival airports as visited."""
        try:
            global AIRPORTS_CACHE
            targets = [ic for ic in (dep_icao, arr_icao) if ic and str(ic).strip()]
            updated = dispatch_engine.record_airport_visit(targets, source=source)
            if updated and isinstance(AIRPORTS_CACHE, list):
                for ap in AIRPORTS_CACHE:
                    if isinstance(ap, dict):
                        ic = str(ap.get("icao") or "").strip().upper()
                        if ic in updated:
                            ap["visit_count"] = updated[ic].get("visit_count", 1)
                            ap["last_visited_at"] = updated[ic].get("last_visited_at")
            if updated:
                Api._invalidate_scenery_caches()
                Api._invalidate_logbook_caches()
            return json.dumps({"status": "ok", "updated": updated}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def get_live_weather_batch(self, icaos_json, force_refresh=False):
        """Batch fetches live METAR weather and classifications for a list of ICAOs."""
        try:
            if isinstance(icaos_json, str):
                try:
                    icaos = json.loads(icaos_json)
                except Exception:
                    icaos = [x.strip() for x in icaos_json.split(",") if x.strip()]
            elif isinstance(icaos_json, (list, tuple, set)):
                icaos = list(icaos_json)
            else:
                icaos = []
            wx = dispatch_engine.get_cached_or_fetch_weather_batch(
                icaos,
                force_refresh=bool(force_refresh),
                network_fetch=True,
            )
            return json.dumps({"status": "ok", "weather": wx}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def get_challenging_airports_db(self):
        """Returns the curated Cat B / Cat C challenging airports lookup table for Dispatch."""
        try:
            import challenging_airports
            data = challenging_airports.get_all_challenging_airports()
            return json.dumps({"status": "ok", "count": len(data), "airports": data}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "count": 0, "airports": {}, "message": str(e)}, ensure_ascii=False)

    def estimate_dispatch_flight_points(self, payload_json="{}"):
        """Estimates Flight Points for a 1..4-leg Dispatch rotation (Batch 15A)."""
        try:
            import flight_points_engine
            payload = json.loads(payload_json) if isinstance(payload_json, str) else (payload_json or {})
            legs = payload.get("legs") or []
            visited = payload.get("visited_icaos")
            mode = str(payload.get("mode") or "ESTIMATED").upper()
            res = flight_points_engine.estimate_rotation_points(
                legs=legs,
                visited_icaos=visited,
                mode=mode,
            )
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "total_pts": 0, "message": str(e)}, ensure_ascii=False)

    def get_airport_dispatch_routes(self, origin_icao, include_weather=True):
        """Returns enriched airline routes for an origin airport with aircraft compatibility, duration, livery ownership, visit status, and solar/weather badges."""
        if IS_LITE:
            return json.dumps({"status": "locked", "is_lite": True, "routes": [], "message": "Smart Dispatch is only available in SceneryX Pro."}, ensure_ascii=False)
        try:
            res = dispatch_engine.get_airport_dispatch_routes(origin_icao, include_weather=bool(include_weather))
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def get_route_pair_airlines(self, origin_icao, dest_icao):
        """Returns all real-world airlines operating origin_icao -> dest_icao with Hangar livery & fleet metadata."""
        try:
            res = dispatch_engine.get_route_pair_airlines(origin_icao, dest_icao)
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def get_or_cache_airline_logos(self, items_json="[]", allow_network=True):
        """Resolves airline logos from local disk cache (%APPDATA%\\SceneryX\\airline_logos) or multi-source lookup."""
        try:
            items = json.loads(items_json) if isinstance(items_json, str) else (items_json or [])
            res = hangar_scanner.get_or_cache_airline_logos(items, allow_network=bool(allow_network))
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "logos": {}, "message": str(e)}, ensure_ascii=False)

    def evaluate_route_aircraft_compatibility(self, origin_icao, dest_icao, airline_name=""):
        """Evaluates aircraft compatibility, flight duration, and livery match for a single route."""
        try:
            res = dispatch_engine.evaluate_route_compatibility(
                origin_icao=origin_icao,
                dest_icao=dest_icao,
                airline_name=airline_name,
            )
            return json.dumps({"status": "ok", "route": res}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def get_solar_arrival_status(self, lat, lon, duration_min=0):
        """Computes local arrival sun altitude and Sunset / Golden Hour classification."""
        try:
            res = dispatch_engine.compute_solar_arrival_status(lat=lat, lon=lon, duration_min=duration_min)
            return json.dumps({"status": "ok", "solar": res}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    # ==========================================================================
    # PHASE 3: GLOBAL & LOCAL "FLIGHT FINDER" (`DISPATCH`) API
    # ==========================================================================
    def search_dispatch_flights(self, filters_json="{}"):
        """Searches for real-world airline routes and multi-leg rotations matching user Hangar, Scenery, Duration, Unvisited, and Live Weather filters."""
        if IS_LITE:
            return json.dumps({"status": "locked", "is_lite": True, "results": [], "message": "Smart Dispatch is only available in SceneryX Pro."}, ensure_ascii=False)
        try:
            if isinstance(filters_json, str):
                try:
                    filters = json.loads(filters_json) if filters_json.strip() else {}
                except Exception:
                    filters = {}
            elif isinstance(filters_json, dict):
                filters = dict(filters_json)
            else:
                filters = {}

            now_ts = time.time()
            # Keep dispatch_engine's fast hangar cache warm from Api._HANGAR_STATE_OBJ_CACHE to avoid 360ms disk-stat stalls
            try:
                if Api._HANGAR_STATE_OBJ_CACHE is not None and (now_ts - Api._HANGAR_JSON_CACHE_TS) < 120.0:
                    fc = getattr(dispatch_engine, "_HANGAR_STATE_FAST_CACHE", None)
                    if isinstance(fc, dict) and fc.get("data") is not None and (now_ts - float(fc.get("ts") or 0.0)) >= 2.0:
                        fc["ts"] = now_ts
            except Exception:
                pass

            is_surprise = bool(filters.get("surprise_me", False))
            is_shuffle = bool(filters.get("shuffle", False))
            has_time_override = filters.get("now_ts_override") is not None

            # Canonical filter signature (excluding per-roll shuffle_seed)
            sig_dict = {k: v for k, v in filters.items() if k not in ("shuffle_seed", "now_ts_override")}
            base_sig = json.dumps(sig_dict, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
            ver_tuple = (Api._HANGAR_CACHE_VER, Api._SCENERY_CACHE_VER, Api._LOGBOOK_CACHE_VER)
            cache_key = (base_sig, ver_tuple)

            # Fast Path 1: Memoized Surprise/Reroll Deck (<2ms warm rerolls with anti-repetition + async replenishment!)
            if is_surprise and not has_time_override:
                deck_hit = None
                needs_replenish = False
                with Api._CACHE_LOCK:
                    entry = Api._DISPATCH_REROLL_DECK_CACHE.get(cache_key)
                    if entry and (now_ts - entry["ts"]) < 90.0:
                        pool = entry["pool"]
                        idx = entry["cursor"]
                        if pool and idx < len(pool):
                            rotated = pool[idx:] + pool[:idx]
                            entry["cursor"] = idx + 1
                            deck_hit = dict(entry["meta"])
                            deck_hit["results"] = rotated[: max(1, min(len(rotated), int(filters.get("limit") or 60)))]
                            deck_hit["is_lite"] = IS_LITE
                            deck_hit["_cache_hit"] = True
                            remaining = len(pool) - entry["cursor"]
                            if remaining <= 6 and not entry.get("replenishing"):
                                entry["replenishing"] = True
                                needs_replenish = True

                if needs_replenish:
                    def _bg_replenish_deck(f_copy, c_key):
                        try:
                            f_copy = dict(f_copy)
                            f_copy["shuffle_seed"] = int(time.time() * 1000) ^ (id(f_copy) & 0xFFFF)
                            f_copy["limit"] = max(80, int(f_copy.get("limit") or 60))
                            fresh = dispatch_engine.search_global_dispatch_flights(filters=f_copy)
                            f_pool = list(fresh.get("results") or [])
                            f_meta = {k: v for k, v in fresh.items() if k != "results"}
                            with Api._CACHE_LOCK:
                                Api._DISPATCH_REROLL_DECK_CACHE[c_key] = {
                                    "ts": time.time(),
                                    "pool": f_pool,
                                    "meta": f_meta,
                                    "cursor": 0,
                                    "replenishing": False,
                                }
                        except Exception:
                            with Api._CACHE_LOCK:
                                e2 = Api._DISPATCH_REROLL_DECK_CACHE.get(c_key)
                                if e2:
                                    e2["replenishing"] = False
                    threading.Thread(target=_bg_replenish_deck, args=(filters, cache_key), daemon=True).start()

                if deck_hit is not None:
                    return json.dumps(deck_hit, ensure_ascii=False)

                # Cache miss -> build a rich shuffled deck (up to 80 routes) so subsequent rerolls are instant
                req_limit = int(filters.get("limit") or 60)
                stock_filters = dict(filters)
                stock_filters["limit"] = max(80, req_limit)
                res = dispatch_engine.search_global_dispatch_flights(filters=stock_filters)
                res["is_lite"] = IS_LITE
                pool = list(res.get("results") or [])
                if len(pool) > 1:
                    meta_copy = {k: v for k, v in res.items() if k != "results"}
                    with Api._CACHE_LOCK:
                        if len(Api._DISPATCH_REROLL_DECK_CACHE) > 24:
                            Api._DISPATCH_REROLL_DECK_CACHE.clear()
                        Api._DISPATCH_REROLL_DECK_CACHE[cache_key] = {
                            "ts": time.time(),
                            "pool": pool,
                            "meta": meta_copy,
                            "cursor": 1,
                            "replenishing": False,
                        }
                if len(pool) > req_limit:
                    res = dict(res)
                    res["results"] = pool[:req_limit]
                return json.dumps(res, ensure_ascii=False)

            # Fast Path 2: Non-shuffled deterministic filter search cache (30s TTL)
            if not is_shuffle and not has_time_override:
                with Api._CACHE_LOCK:
                    cached_s = Api._DISPATCH_SEARCH_CACHE.get(cache_key)
                    if cached_s and (now_ts - cached_s[0]) < 30.0:
                        return cached_s[1]

            res = dispatch_engine.search_global_dispatch_flights(filters=filters)
            res["is_lite"] = IS_LITE
            out_json = json.dumps(res, ensure_ascii=False)
            if not is_shuffle and not has_time_override:
                with Api._CACHE_LOCK:
                    if len(Api._DISPATCH_SEARCH_CACHE) > 32:
                        Api._DISPATCH_SEARCH_CACHE.clear()
                    Api._DISPATCH_SEARCH_CACHE[cache_key] = (now_ts, out_json)
            return out_json
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def reset_surprise_session_history(self):
        """Clears the in-memory Surprise Me session anti-repetition history ring."""
        try:
            dispatch_engine.clear_surprise_session_history()
            with Api._CACHE_LOCK:
                Api._DISPATCH_REROLL_DECK_CACHE.clear()
            return json.dumps({"status": "ok"}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def check_airline_route_pair(self, airline_name, dep_icao, arr_icao):
        """Authoritative O(1) routes_db verification: returns True only if airline genuinely operates dep->arr."""
        try:
            valid = dispatch_engine.check_airline_route_pair(airline_name, dep_icao, arr_icao)
            return json.dumps({"status": "ok", "valid": bool(valid)}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "valid": False, "message": str(e)}, ensure_ascii=False)

    def get_airline_return_target(self, airline_name, from_icao, home_icao="", prev_dep_icao=""):
        """Resolves a verified real return target in routes_db for Add Return (home first, else prev_dep, never fake)."""
        try:
            res = dispatch_engine.get_airline_return_target(airline_name, from_icao, home_icao, prev_dep_icao)
            return json.dumps({"status": "ok", **res}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "valid": False, "to_icao": "", "message": str(e)}, ensure_ascii=False)

    def get_sim_live_time(self):
        """
        Returns live in-simulator UTC & Local time via SimConnect if MSFS is running.
        Gracefully reports `sim_time_available=False` if MSFS is offline or still on main menu.
        """
        try:
            sim_running = bool(self._is_sim_running_guard())
            telem = {}
            try:
                telem = flight_perf_tracker.SIMCONNECT_CLIENT.get_data() or {}
            except Exception:
                telem = {}

            sc_connected = bool(telem.get("connected"))
            zulu_sec = telem.get("zulu_time_sec")
            local_sec = telem.get("local_time_sec")

            if sim_running and sc_connected and zulu_sec is not None:
                z_total_min = int(round(float(zulu_sec) / 60.0)) % 1440
                z_hh = (z_total_min // 60) % 24
                z_mm = z_total_min % 60
                utc_hhmm = f"{z_hh:02d}:{z_mm:02d}"

                local_hhmm = None
                if local_sec is not None:
                    l_total_min = int(round(float(local_sec) / 60.0)) % 1440
                    l_hh = (l_total_min // 60) % 24
                    l_mm = l_total_min % 60
                    local_hhmm = f"{l_hh:02d}:{l_mm:02d}"

                import flight_remote_server as _frs_tm
                ref_dt, _, _, z_date_str = _frs_tm._resolve_sim_zulu_clock(telem)
                return json.dumps({
                    "status": "ok",
                    "sim_running": True,
                    "simconnect_connected": True,
                    "sim_time_available": True,
                    "in_flight": bool(telem.get("in_flight") or telem.get("aircraft")),
                    "on_ground": telem.get("on_ground"),
                    "parking_brake": telem.get("parking_brake"),
                    "engines_running": telem.get("engines_running"),
                    "utc_minutes": z_total_min,
                    "utc_hh": z_hh,
                    "utc_mm": z_mm,
                    "utc_hhmm": utc_hhmm,
                    "zulu_year": ref_dt.year,
                    "zulu_month": ref_dt.month,
                    "zulu_day": ref_dt.day,
                    "zulu_date_str": z_date_str,
                    "local_hhmm": local_hhmm,
                }, ensure_ascii=False)

            return json.dumps({
                "status": "ok",
                "sim_running": sim_running,
                "simconnect_connected": sc_connected,
                "sim_time_available": False,
                "in_flight": False,
                "utc_minutes": None,
                "utc_hhmm": None,
                "zulu_date_str": None,
                "local_hhmm": None,
            }, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "sim_running": False, "sim_time_available": False, "message": str(e)}, ensure_ascii=False)

    def get_dispatch_rotation_clock_state(self):
        """Returns live rotation clock, 3-mode mismatch status, OOOI timestamps & punctuality delta."""
        if IS_LITE:
            return json.dumps({"status": "locked", "is_lite": True, "has_rotation": False}, ensure_ascii=False)
        try:
            import flight_remote_server
            snap = flight_remote_server.get_dispatch_rotation_telemetry_snapshot()
            return json.dumps({"status": "ok", **snap}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "has_rotation": False, "message": str(e)}, ensure_ascii=False)

    def sync_rotation_to_sim_clock(self):
        """1-click Sync Rotation to Sim Clock: re-anchors active rotation on MSFS SimConnect Zulu + 30m."""
        if IS_LITE:
            return json.dumps({"status": "locked", "is_lite": True}, ensure_ascii=False)
        try:
            import flight_remote_server
            res = flight_remote_server.sync_dispatch_rotation_to_sim_clock()
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def dispatch_ready_now(self):
        """1-click READY NOW (+5m): snaps current unflown leg STD to active clock + 5 min and cascades subsequent legs."""
        if IS_LITE:
            return json.dumps({"status": "locked", "is_lite": True}, ensure_ascii=False)
        try:
            import flight_remote_server
            res = flight_remote_server.snap_current_leg_ready_now()
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def get_restorable_active_rotation(self):
        """Returns any persisted inter-session Crew Break rotation (1 <= completed < total) restored from active_rotation.json."""
        if IS_LITE:
            return json.dumps({"status": "locked", "is_lite": True, "restorable": False}, ensure_ascii=False)
        try:
            import flight_remote_server
            res = flight_remote_server.get_restorable_active_rotation_payload()
            return json.dumps({"status": "ok", **res}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "restorable": False, "message": str(e)}, ensure_ascii=False)

    def get_flight_resume_state(self):
        """Flight resume: whether SceneryX picked a leg in progress up again (SceneryX restarted / MSFS restarted)."""
        if IS_LITE:
            return json.dumps({"status": "locked", "is_lite": True, "notice": None, "pending": None}, ensure_ascii=False)
        try:
            import flight_remote_server
            import flight_resume
            res = {"status": "ok", **flight_resume.get_status()}
            if res.get("notice"):
                res["rotation"] = flight_remote_server.get_dispatch_rotation_telemetry_snapshot()
                with flight_remote_server._DISPATCH_ROTATION_LOCK:
                    blob = flight_remote_server._DISPATCH_ROTATION_STATE.get("desktop_rotation_blob")
                    res["desktop_rotation_blob"] = dict(blob) if isinstance(blob, dict) else None
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "notice": None, "pending": None, "message": str(e)}, ensure_ascii=False)

    def dismiss_flight_resume_notice(self):
        """The pilot read the 'flight resumed' banner."""
        try:
            import flight_resume
            flight_resume.dismiss_notice()
            return json.dumps({"status": "ok"}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def abandon_flight_resume(self):
        """The pilot does not want the resumed leg: forget it (nothing is written to the logbook)."""
        try:
            import flight_resume
            return json.dumps(flight_resume.abandon(), ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def dispatch_pause_rotation(self, mode="timer_only"):
        """Unified PAUSE ROTATION controller: Ground ('timer_only' | 'full_sim' | 'save_end_duty') or Airborne ('full_sim')."""
        try:
            import flight_remote_server
            clean_m = str(mode or "timer_only").strip().lower()
            iso_info = self._get_active_isolation_info() if clean_m == "save_end_duty" else None
            res = flight_remote_server.pause_dispatch_rotation(mode=clean_m, isolation_state=iso_info)
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def dispatch_resume_rotation(self):
        """Unified RESUME ROTATION controller: unpauses SimConnect if full_sim, shifts schedule forward with zero delay penalty."""
        try:
            import flight_remote_server
            res = flight_remote_server.resume_dispatch_rotation()
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def dispatch_hold_turnaround(self):
        """Backward-compatible alias for dispatch_pause_rotation('timer_only')."""
        return self.dispatch_pause_rotation(mode="timer_only")

    def dispatch_resume_turnaround(self):
        """Backward-compatible alias for dispatch_resume_rotation()."""
        return self.dispatch_resume_rotation()

    def dispatch_discard_rotation(self):
        """Discards active or restored rotation and permanently removes active_rotation.json & saved_rotation_hold.json."""
        try:
            import flight_remote_server
            res = flight_remote_server.discard_active_rotation()
            Api._invalidate_logbook_caches()
            deferred_auto_restore = False
            try:
                if self._is_sim_running_guard():
                    iso_info = self._get_active_isolation_info()
                    if iso_info.get("has_any_isolation"):
                        self._set_pending_auto_restore(True)
                        deferred_auto_restore = True
            except Exception as ar_err:
                print(f"[DispatchCancel] Deferred auto-restore arm notice: {ar_err}")
            if isinstance(res, dict):
                res["deferred_auto_restore"] = deferred_auto_restore
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def get_saved_rotation_hold(self):
        """Returns any saved HOLD rotation snapshot from %APPDATA%\\SceneryX\\saved_rotation_hold.json for startup Resume modal."""
        try:
            import flight_remote_server
            res = flight_remote_server.load_saved_rotation_hold()
            return json.dumps({"status": "ok", **res}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "has_saved_hold": False, "message": str(e)}, ensure_ascii=False)

    def resume_saved_rotation_hold(self, auto_regen_ofp=True):
        """Resumes saved HOLD rotation, re-anchors active leg to Now + 30m, cascades legs, and triggers automatic SimBrief OFP regen."""
        try:
            import flight_remote_server
            res = flight_remote_server.resume_saved_rotation_hold(auto_regen_ofp=bool(auto_regen_ofp))
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def discard_saved_rotation_hold(self):
        """Discards saved HOLD rotation snapshot and clears active rotation state."""
        try:
            import flight_remote_server
            res = flight_remote_server.discard_active_rotation()
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def save_rotation_hold_and_quit(self):
        """Saves rich rotation + SimConnect aircraft/stand snapshot to saved_rotation_hold.json, then exits Scenery X cleanly."""
        try:
            import flight_remote_server
            iso_info = self._get_active_isolation_info()
            flight_remote_server.save_rotation_hold_snapshot(isolation_state=iso_info, reason="save_and_quit")
        except Exception as e:
            print(f"[ExitGuard] Save rotation hold warning: {e}")
        sim_running = False
        try:
            sim_running = bool(self._is_sim_running_guard())
        except Exception:
            sim_running = False
        return self.exit_app(restore=(not sim_running), pending_auto_restore=sim_running)

    def discard_rotation_and_quit(self):
        """Discards active rotation & saved hold snapshot, then exits Scenery X cleanly."""
        try:
            import flight_remote_server
            flight_remote_server.discard_active_rotation()
        except Exception as e:
            print(f"[ExitGuard] Discard rotation warning: {e}")
        sim_running = False
        try:
            sim_running = bool(self._is_sim_running_guard())
        except Exception:
            sim_running = False
        return self.exit_app(restore=(not sim_running), pending_auto_restore=sim_running)

    def reposition_to_saved_stand(self):
        """Optional 1-click ground reposition helper when SimConnect is parked > 60m from saved stand."""
        try:
            import flight_remote_server
            res = flight_remote_server.reposition_to_saved_stand()
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def set_sim_clock_to_custom_std(self):
        """Attempts to set MSFS SimConnect Zulu clock to match the Custom STD pre-departure window."""
        try:
            import flight_remote_server
            res = flight_remote_server.set_sim_clock_to_custom_std()
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def get_logbook_entries(self, search="", status_filter="ALL", sort="newest", limit=500):
        """Returns completed Dispatched flights + KPIs from %APPDATA%\\SceneryX\\logbook.db (RAM-cached by DB mtime)."""
        if IS_LITE:
            return json.dumps({"status": "locked", "is_lite": True, "flights": [], "kpis": {}, "rotations": []}, ensure_ascii=False)
        try:
            Api._ensure_logbook_perf_indexes()
            s_q = str(search or "")
            st_f = str(status_filter or "ALL")
            so_f = str(sort or "newest")
            lim_i = int(limit or 500)
            db_mt = Api._get_logbook_db_mtime()
            c_key = ("entries", s_q, st_f, so_f, lim_i, db_mt, Api._LOGBOOK_CACHE_VER)
            with Api._CACHE_LOCK:
                hit = Api._LOGBOOK_MEM_CACHE.get(c_key)
                if hit is not None:
                    return hit
            import logbook_db
            flights = logbook_db.list_flights(
                search=s_q,
                status_filter=st_f,
                sort=so_f,
                limit=lim_i,
            )
            kpis = logbook_db.get_logbook_kpis()
            rotations = logbook_db.list_rotations()
            out = json.dumps({"status": "ok", "flights": flights, "kpis": kpis, "rotations": rotations}, ensure_ascii=False)
            with Api._CACHE_LOCK:
                if len(Api._LOGBOOK_MEM_CACHE) > 64:
                    Api._LOGBOOK_MEM_CACHE.clear()
                Api._LOGBOOK_MEM_CACHE[c_key] = out
            return out
        except Exception as e:
            return json.dumps({"status": "error", "flights": [], "kpis": {}, "message": str(e)}, ensure_ascii=False)

    def get_pilot_hub_analytics(self, period="ALL"):
        """Returns read-only Pilot Hub analytics, records, scenery library ROI & flown route arcs (RAM-cached + shared AIRPORTS_CACHE)."""
        if IS_LITE:
            return json.dumps({"status": "locked", "is_lite": True}, ensure_ascii=False)
        try:
            Api._ensure_logbook_perf_indexes()
            p_str = str(period or "ALL").strip().upper()
            db_mt = Api._get_logbook_db_mtime()
            c_key = ("analytics", p_str, db_mt, Api._SCENERY_CACHE_VER, Api._LOGBOOK_CACHE_VER)
            with Api._CACHE_LOCK:
                hit = Api._LOGBOOK_MEM_CACHE.get(c_key)
                if hit is not None:
                    return hit
            import logbook_db
            inst_override = AIRPORTS_CACHE if (isinstance(AIRPORTS_CACHE, list) and AIRPORTS_CACHE) else None
            payload = logbook_db.get_pilot_hub_analytics(
                period=p_str,
                installed_airports_override=inst_override,
            )
            out = json.dumps(payload, ensure_ascii=False)
            with Api._CACHE_LOCK:
                if len(Api._LOGBOOK_MEM_CACHE) > 64:
                    Api._LOGBOOK_MEM_CACHE.clear()
                Api._LOGBOOK_MEM_CACHE[c_key] = out
            return out
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def save_duty_card_png(self, png_base64, filename_hint=""):
        """Validates and saves a rendered Duty Card PNG into Downloads/SceneryX."""
        try:
            import duty_share_client
            res = duty_share_client.save_duty_card_png(str(png_base64 or ""), filename_hint=str(filename_hint or ""))
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def copy_duty_card_to_clipboard(self, png_base64):
        """Copies a rendered Duty Card PNG directly to the Windows clipboard (CF_DIB)."""
        try:
            import duty_share_client
            res = duty_share_client.copy_duty_card_png_to_clipboard(str(png_base64 or ""))
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "copied": False, "message": str(e)}, ensure_ascii=False)

    def reveal_duty_card_file(self, file_path):
        """Reveals a saved Duty Card PNG in Windows Explorer."""
        try:
            import duty_share_client
            res = duty_share_client.reveal_duty_card_file(str(file_path or ""))
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "opened": False, "message": str(e)}, ensure_ascii=False)

    def get_community_profile(self):
        """Returns persistent pilot identity (`pilot_id` UUIDv4, `callsign`, sync status) for Supabase Community Leaderboard."""
        try:
            import leaderboard_sync
            ident = leaderboard_sync.load_local_identity()
            return json.dumps({
                "status": "ok",
                "profile": ident,
                "cloud_configured": True,
            }, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def update_community_profile(self, updates_json):
        """Saves sanitized pilot callsign (2..24 chars) and triggers non-blocking Supabase profile upsert."""
        try:
            import leaderboard_sync
            updates = json.loads(updates_json) if isinstance(updates_json, str) else (updates_json or {})
            upd = updates if isinstance(updates, dict) else {}
            raw_cs = upd.get("callsign") if "callsign" in upd else upd.get("pilot_handle", "")
            res = leaderboard_sync.save_local_callsign(raw_cs)
            if res.get("status") == "ok":
                leaderboard_sync.sync_leaderboard_profile_async()
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def sync_leaderboard_profile(self):
        """Upserts local pilot aggregate profile (1 row per pilot_id) to Supabase and refreshes local cache."""
        if IS_LITE:
            return json.dumps({"status": "locked", "is_lite": True, "synced": False}, ensure_ascii=False)
        try:
            import leaderboard_sync
            res = leaderboard_sync.sync_leaderboard_profile()
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "synced": False, "message": str(e)}, ensure_ascii=False)

    def get_community_leaderboard(self, category="career_points", limit=50):
        """Fetches top N global pilot standings from Supabase with graceful offline cache fallback."""
        if IS_LITE:
            return json.dumps({"status": "locked", "is_lite": True, "entries": []}, ensure_ascii=False)
        try:
            import leaderboard_sync
            res = leaderboard_sync.get_community_leaderboard(category=str(category or "career_points"), limit=int(limit or 50))
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def get_pilot_hub_leaderboard(self, week="current", category="career_points"):
        """Backward-compatible wrapper routing to global Supabase 1-row-per-pilot standings."""
        return self.get_community_leaderboard(category=str(category or "career_points"), limit=50)

    def sync_pilot_hub_weekly_best(self):
        """Backward-compatible wrapper routing to Supabase 1-row-per-pilot upsert."""
        return self.sync_leaderboard_profile()

    def get_logbook_count(self):
        """Returns lightweight total flight count for the DISPATCH Logbook (N) header pill (RAM-cached by DB mtime)."""
        if IS_LITE:
            return json.dumps({"status": "ok", "is_lite": True, "total_flights": 0, "kpis": {}}, ensure_ascii=False)
        try:
            Api._ensure_logbook_perf_indexes()
            db_mt = Api._get_logbook_db_mtime()
            c_key = ("count", db_mt, Api._LOGBOOK_CACHE_VER)
            with Api._CACHE_LOCK:
                hit = Api._LOGBOOK_MEM_CACHE.get(c_key)
                if hit is not None:
                    return hit
            import logbook_db
            kpis = logbook_db.get_logbook_kpis()
            out = json.dumps({"status": "ok", "total_flights": int(kpis.get("total_flights") or 0), "kpis": kpis}, ensure_ascii=False)
            with Api._CACHE_LOCK:
                Api._LOGBOOK_MEM_CACHE[c_key] = out
            return out
        except Exception as e:
            return json.dumps({"status": "error", "total_flights": 0, "message": str(e)}, ensure_ascii=False)

    def delete_logbook_entry(self, flight_id):
        """Deletes a single logbook flight entry by ID and returns refreshed KPIs."""
        try:
            import logbook_db
            deleted = logbook_db.delete_flight(int(flight_id))
            Api._invalidate_logbook_caches()
            kpis = logbook_db.get_logbook_kpis()
            return json.dumps({"status": "ok", "deleted": deleted, "id": int(flight_id), "kpis": kpis}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "deleted": False, "message": str(e)}, ensure_ascii=False)

    def reset_pilot_logbook(self):
        """Mini-Batch 15W: Surgically wipes ONLY Pilot Logbook career tables/caches and syncs 0-point profile to Supabase."""
        try:
            import leaderboard_sync
            res = leaderboard_sync.reset_pilot_logbook(sync_supabase=True, sync_async=True)
            Api._invalidate_logbook_caches()
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"ok": False, "status": "error", "message": str(e)}, ensure_ascii=False)

    def graceful_auto_close_after_msfs(self):
        """
        Gracefully closes Scenery X when MSFS transitions from RUNNING -> STOPPED
        and `close_with_msfs` is enabled in Settings.
        Always executes a silent scenery auto-restore on disk before exiting if MSFS is stopped.
        """
        try:
            if not self._is_sim_running_guard():
                try:
                    self._perform_silent_auto_restore(reason="msfs_auto_close", skip_rescan=True)
                except Exception as ar_err:
                    print(f"[AutoRestore] Auto-close restore notice: {ar_err}")
            self._force_closing = True
            sb_child = getattr(self, "_simbrief_child_window", None)
            self._simbrief_child_window = None
            if sb_child is not None:
                try:
                    sb_child.destroy()
                except Exception:
                    pass
            sb_bg = getattr(self, "_simbrief_bg_window", None)
            self._simbrief_bg_window = None
            if sb_bg is not None:
                try:
                    sb_bg.destroy()
                except Exception:
                    pass
            try:
                if flight_perf_tracker.BLACKBOX.is_running:
                    flight_perf_tracker.BLACKBOX.suspend_for_resume()
            except Exception:
                pass
            try:
                import flight_remote_server
                flight_remote_server.stop_remote_server()
            except Exception:
                pass
            if getattr(self, "_tray_icon", None):
                try:
                    self._tray_icon.stop()
                except Exception:
                    pass
            main_win = self._get_main_pywebview_window()
            if main_win is not None:
                try:
                    main_win.destroy()
                except Exception:
                    pass
            threading.Timer(0.25, lambda: os._exit(0)).start()
        except Exception:
            os._exit(0)

    # ==========================================================================
    # CENTERED COMPACT SIMBRIEF POPUP WINDOW (PERSISTENT NAVIGRAPH COOKIES)
    # ==========================================================================
    def _get_main_pywebview_window(self):
        win_obj = getattr(self, "_window", None) or getattr(Api, "_main_window_instance", None)
        if win_obj is None and hasattr(webview, "windows") and webview.windows:
            win_obj = webview.windows[0]
        return win_obj

    def _notify_main_airframes_synced(self, raw_items):
        """Saves captured SimBrief Saved Airframes and pushes updated Hangar state to the main UI."""
        try:
            if isinstance(raw_items, str):
                parsed = json.loads(raw_items) if raw_items.strip() else []
            elif isinstance(raw_items, list):
                parsed = raw_items
            else:
                parsed = []
            if not parsed:
                return {"status": "noop", "synced_count": 0}
            sync_res = hangar_scanner.save_synced_simbrief_airframes(parsed, merge=True)
            if sync_res.get("updated_in_pass", 0) > 0:
                m_win = self._get_main_pywebview_window()
                if m_win is not None:
                    def _push():
                        try:
                            m_win.evaluate_js(
                                f"window.onSimBriefAirframesSynced && window.onSimBriefAirframesSynced({int(sync_res.get('synced_count', 0))})"
                            )
                        except Exception:
                            pass
                    threading.Timer(0.08, _push).start()
            return sync_res
        except Exception as err:
            return {"status": "error", "message": str(err)}

    def _inject_simbrief_child_bridge(self, sb_win):
        """
        Injects:
          1. A clean flat matte docked bottom bar inside the SimBrief child window (either 'RETURN TO DISPATCH' /
             'IMPORT OFP' during flight dispatch, or 'SYNC & CLOSE' when managing Saved Airframes).
          2. Passive read-only Saved Airframes extractor (XHR/fetch JSON + Angular/Storage + DOM `/airframes`
             and `<select>` airframe options) that automatically caches user Saved Airframes (`airframe_id`,
             `base_type`, `reg`, `label`, `selcal`) into Scenery X.
        """
        sync_only_flag = "true" if getattr(self, "_simbrief_sync_only_mode", False) else "false"
        try:
            _cur_lang = str((get_settings() or {}).get("language") or "en").strip().lower()
        except Exception:
            _cur_lang = "en"
        is_fr_flag = "true" if _cur_lang.startswith("fr") else "false"
        all_official_ids = set(hangar_scanner._OFFICIAL_PRESET_ID_SET) | set(hangar_scanner._OFFICIAL_PRESET_BASETYPE_BY_ID.keys())
        official_ids_json = json.dumps({pid: 1 for pid in sorted(all_official_ids)})
        public_authors_json = json.dumps({aid: 1 for aid in sorted(hangar_scanner._KNOWN_PUBLIC_PRESET_AUTHOR_IDS)})
        js_code = r"""
        (function() {
            var SYNC_ONLY = __SYNC_ONLY_FLAG__;
            var IS_FR = __IS_FR_FLAG__;
            var OFFICIAL_PRESET_IDS = __OFFICIAL_PRESET_IDS__;
            var PUBLIC_AUTHOR_PREFIXES = __PUBLIC_AUTHOR_PREFIXES__;
            window.__sxCollectedAirframes = window.__sxCollectedAirframes || {};
            window.__sxLastPushedSig = window.__sxLastPushedSig || '';
            window.__sxProbedUrls = window.__sxProbedUrls || {};

            function normStr(v) { return (v === undefined || v === null) ? '' : String(v).trim(); }
            function isAfId(s) { return /^\d+_\d+$/.test(normStr(s)); }
            function hasAuthorCreditTag(s) { return /\[\s*credit\s*:/i.test(normStr(s)); }
            var BOGUS_REG_SET = {
                CREDIT:1, CUSTOM:1, SAVED:1, DEFAULT:1, SELECT:1, NONE:1, GENERIC:1, UNKNOWN:1,
                AIRBUS:1, BOEING:1, FENIX:1, TOLISS:1, XPLANE:1, PMDG:1, FSLABS:1, INIBUILDS:1,
                FLYBYWIRE:1, SYNAPTIC:1, HEADWIND:1, HORIZON:1, AEROSOFT:1, LEONARDO:1, MADDOG:1,
                SHARKLET:1, SHARKLETS:1, WINGTIP:1, FENCE:1, MODERN:1, CLASSIC:1, STANDARD:1,
                SINGLE:1, CABIN:1, CARGO:1, FREIGHT:1, FREIGHTER:1, FLEET:1, LIVERY:1, AIRFRAME:1,
                CFM56:1, V2500:1, V2527:1, V2533:1, LEAP1A:1, LEAP1B:1, PW1100:1, TRENT:1, GE90:1,
                SERIES:1, SPIRIT:1, SPECIAL:1, PRIVATE:1, SUPER:1, PRIME:1, SPAIN:1, SWISS:1,
                FRENCH:1, GERMAN:1, GLOBAL:1, PRESET:1, AUTHOR:1, SHARED:1, OPTION:1, OPTIONS:1,
                NORMAL:1, MEDIUM:1, WEIGHT:1, EUROPE:1, SYSTEM:1
            };
            function looksLikeReg(s) {
                var u = normStr(s).toUpperCase().replace(/^[\[\(\s]+|[\]\)\s]+$/g, '');
                if (!u || u.length < 4 || u.length > 9) return false;
                var alnum = u.replace(/[^A-Z0-9]/g, '');
                if (alnum.length < 4 || alnum.length > 8 || BOGUS_REG_SET[alnum] || BOGUS_REG_SET[u]) return false;
                if (u.indexOf('-') !== -1) {
                    if (/^(?:[FGDBCMI]-[A-Z]{4}|B-[0-9]{4,5}|B-[A-Z0-9]{3,4})$/.test(u)) return true;
                    var mHyp = u.match(/^([A-Z]{2}|[0-9][A-Z]|[A-Z][0-9])-([A-Z0-9]{2,5})$/);
                    if (mHyp) {
                        var pfx = mHyp[1];
                        var sfx = mHyp[2];
                        if (/^(CF|IA|PW|GE|RR|SL|WT|WF|AC|FL)$/.test(pfx)) return false;
                        if (/^(AN|TU|IL|MD|DC|CR|ER|AT|DH|RJ)$/.test(pfx) && /^\d+$/.test(sfx)) return false;
                        return true;
                    }
                    return false;
                }
                if (/^(?:N[1-9][0-9]{0,4}[A-Z]{0,2}|JA[0-9]{2,4}[A-Z0-9]{0,2}|HL[0-9]{4}|UK[0-9]{5})$/.test(u)) return true;
                if (/^(?:F[BCFGHO][A-Z]{3}|D[ABCEIHK][A-Z]{3}|C[FGI][A-Z]{3}|G[A-Z]{4}|(?:OO|HB|OE|PH|EC|EI|CS|SE|LN|OY|OH|SP|OK|HA|YR|LZ|SX|TC|SU|CN|VH|ZK|VT|PK|A6|A7|9V|9M|HS|VN|XA|XB|XC|PR|PT|PP|LV|CC)[A-Z0-9]{3,4})$/.test(u)) {
                    if (!/^(GROUP|GREAT|GREEN|GLASS|GLIDE|GUARD)$/.test(u)) return true;
                }
                return false;
            }
            function extractValidRegFromText(txt) {
                var cleaned = normStr(txt).replace(/\[[^\]]*\]/g, ' ');
                if (!cleaned) return '';
                var matches = cleaned.toUpperCase().match(/\b([A-Z0-9]{1,2}-[A-Z0-9]{2,5}|N[1-9][0-9]{0,4}[A-Z]{0,2}|JA[0-9]{2,4}[A-Z0-9]{0,2}|HL[0-9]{4}|UK[0-9]{5})\b/g);
                if (matches) {
                    for (var i = 0; i < matches.length; i++) {
                        if (looksLikeReg(matches[i])) return matches[i];
                    }
                }
                return '';
            }
            function looksLikeIcaoType(s) {
                var u = normStr(s).toUpperCase();
                return /^(A\d{2}[0-9A-Z]|B\d{2}[0-9A-Z]|BCS[13]|AT[47][0-9A-Z]|CRJ[1279X]|E[1279][0-9A-Z]{2}|DH8[A-D]|MD[189][0-9]|B46[1-3]|RJ[178][0-9H]|F28|F70|F100|C[0-9]{3}|CL[36][05]|GL[567]T|GLEX|CONC)$/.test(u);
            }
            function detectCurrentPageBaseType() {
                try {
                    var selects = document.querySelectorAll('select');
                    for (var s = 0; s < selects.length; s++) {
                        var sel = selects[s];
                        var opts = sel.options;
                        if (!opts || opts.length < 8) continue;
                        var icaoMatches = 0;
                        for (var k = 0; k < Math.min(opts.length, 40); k++) {
                            var ov = normStr(opts[k].value).replace(/^\d+:\s*'?|'?$/g, '');
                            if (looksLikeIcaoType(ov)) icaoMatches++;
                        }
                        if (icaoMatches >= 5) {
                            var curVal = normStr(sel.value).replace(/^\d+:\s*'?|'?$/g, '');
                            if (looksLikeIcaoType(curVal)) return curVal.toUpperCase();
                            if (sel.selectedIndex >= 0 && opts[sel.selectedIndex]) {
                                var selTxt = normStr(opts[sel.selectedIndex].textContent).split(/[\s\-\u2013\u2014\(\)]+/)[0];
                                if (looksLikeIcaoType(selTxt)) return selTxt.toUpperCase();
                            }
                        }
                    }
                } catch (e) {}
                try {
                    var qp = new URLSearchParams(window.location.search || '');
                    var qBt = normStr(qp.get('basetype')).toUpperCase();
                    if (looksLikeIcaoType(qBt)) return qBt;
                } catch (e) {}
                return '';
            }

            function recordAirframe(afId, baseType, reg, label, selcal, airline) {
                var id = normStr(afId);
                if (!isAfId(id) || OFFICIAL_PRESET_IDS[id]) return;
                var authorPfx = id.split('_')[0];
                if (PUBLIC_AUTHOR_PREFIXES[authorPfx]) return;
                var lbRaw = normStr(label);
                if (hasAuthorCreditTag(lbRaw)) return;
                var lb = lbRaw.replace(/\[\s*credit\s*:[^\]]*\]/gi, '').trim();
                var bt = normStr(baseType).toUpperCase().replace(/[^A-Z0-9]/g, '').slice(0, 4);
                if (bt && !looksLikeIcaoType(bt)) bt = '';
                var rgCand = normStr(reg).toUpperCase().replace(/^[\[\(\s]+|[\]\)\s]+$/g, '');
                var rg = looksLikeReg(rgCand) ? rgCand : '';
                var sc = normStr(selcal).toUpperCase().replace(/[^A-Z]/g, '').slice(0, 4);
                var al = normStr(airline).toUpperCase().replace(/[^A-Z0-9]/g, '').slice(0, 3);
                if (!rg && lb) {
                    rg = extractValidRegFromText(lb);
                }
                if (!rg && /^(?:Fenix\s+Simulations|FSLabs|LatinVFR|iniBuilds|PMDG|FlyByWire|Aerosoft|Just\s+Flight|Leonardo|TFDi|Horizon|Headwind|Black\s+Square|FSS)\s*\(/i.test(lb)) {
                    return;
                }
                if (!bt && lb) {
                    var lbClean = lb.replace(/\[[^\]]*\]/g, ' ');
                    var tokens = lbClean.toUpperCase().split(/[\s\-\u2013\u2014\(\)\[\]\/,:]+/);
                    for (var i = 0; i < tokens.length; i++) {
                        if (looksLikeIcaoType(tokens[i])) { bt = tokens[i]; break; }
                    }
                }
                if (!rg && !bt) return;
                var prev = window.__sxCollectedAirframes[id] || {};
                window.__sxCollectedAirframes[id] = {
                    airframe_id: id,
                    base_type: bt || prev.base_type || '',
                    reg: rg || prev.reg || '',
                    label: lb || prev.label || '',
                    selcal: sc || prev.selcal || '',
                    airline_icao: al || prev.airline_icao || ''
                };
            }

            function walkJsonForAirframes(node, keyHint, inheritedBt, depth, seen) {
                if (!node || depth > 14) return;
                if (/^(?:presets|community|official|addons|default_airframes)$/i.test(normStr(keyHint))) return;
                var nextBt = looksLikeIcaoType(keyHint) ? normStr(keyHint).toUpperCase() : (inheritedBt || '');
                if (Array.isArray(node)) {
                    for (var i = 0; i < Math.min(node.length, 600); i++) {
                        walkJsonForAirframes(node[i], '', nextBt, depth + 1, seen);
                    }
                    return;
                }
                if (typeof node !== 'object') return;
                if (node.nodeType || node === window || node === document) return;
                if (typeof Event !== 'undefined' && node instanceof Event) return;
                if (!seen && typeof WeakSet !== 'undefined') seen = new WeakSet();
                if (seen) {
                    if (seen.has(node)) return;
                    seen.add(node);
                }

                var candId = node.internal_id || node.airframe_id || node.fin_id || (isAfId(keyHint) ? keyHint : '') || (isAfId(node.id) ? node.id : '');
                if (isAfId(candId) && !OFFICIAL_PRESET_IDS[normStr(candId)]) {
                    var bt = node.basetype || node.base_type || node.icao || node.aircraft_icao || node.ac_type || node.type_code || '';
                    if (!looksLikeIcaoType(bt) && looksLikeIcaoType(node.type)) bt = node.type;
                    if (!looksLikeIcaoType(bt) && nextBt) bt = nextBt;
                    var rg = node.reg || node.registration || node.tail || node.tailnum || '';
                    if (!looksLikeReg(rg) && looksLikeReg(node.fin)) rg = node.fin;
                    var comments = node.comments || node.airframe_comments || node.airframe_name || node.label || node.description || node.title || node.name || '';
                    var eng = node.engines || node.engine || node.eng || '';
                    var authorCredit = normStr(node.credit || node.author || '');
                    var isCommunityCredited = (authorCredit !== '' && !looksLikeReg(rg)) || hasAuthorCreditTag(comments) || hasAuthorCreditTag(eng);
                    if (!isCommunityCredited) {
                        var lblParts = [];
                        if (comments) lblParts.push(normStr(comments));
                        if (eng && (!comments || normStr(comments).toUpperCase().indexOf(normStr(eng).toUpperCase()) === -1)) lblParts.push(normStr(eng));
                        var sc = node.selcal || '';
                        var al = node.airline || node.icao_airline || node.airline_icao || node.operator || '';
                        if (rg || bt || lblParts.length > 0) {
                            recordAirframe(candId, bt, rg, lblParts.join(' - '), sc, al);
                        }
                    }
                }

                var keys;
                try { keys = Object.keys(node); } catch (e) { return; }
                for (var k = 0; k < Math.min(keys.length, 450); k++) {
                    var prop = keys[k];
                    if (prop === '__proto__' || prop === 'parentView' || prop === 'lView' || prop === 'tView' ||
                        prop === '_Pending' || prop === 'injector' || prop === 'renderer' || prop === 'sanitizer' ||
                        prop === 'router' || prop === 'zone' || prop === '_cdRef') continue;
                    var val;
                    try { val = node[prop]; } catch (e) { continue; }
                    if (val && typeof val === 'object') {
                        walkJsonForAirframes(val, prop, nextBt, depth + 1, seen);
                    }
                }
            }

            // 1. Passive XHR & fetch observer for SimBrief user fleet / airframe payloads
            if (!window.__sxNetHooked) {
                window.__sxNetHooked = true;
                try {
                    var origFetch = window.fetch;
                    if (typeof origFetch === 'function') {
                        window.fetch = function() {
                            return origFetch.apply(this, arguments).then(function(resp) {
                                try {
                                    var ct = (resp.headers && resp.headers.get('content-type')) || '';
                                    if (ct.indexOf('json') !== -1 || (resp.url && /airframe|fleet|options|user|init|load/i.test(resp.url))) {
                                        resp.clone().text().then(function(txt) {
                                            if (txt && txt.length < 3000000 && /"\d+_\d+"/.test(txt)) {
                                                try { walkJsonForAirframes(JSON.parse(txt), '', '', 0, null); flushSyncedAirframes(); } catch (e) {}
                                            }
                                            if (typeof window.__sxEnforceDispatchedCustomForm === 'function') {
                                                setTimeout(window.__sxEnforceDispatchedCustomForm, 65);
                                            }
                                        }).catch(function(){});
                                    }
                                } catch (e) {}
                                return resp;
                            });
                        };
                    }
                    var origOpen = XMLHttpRequest.prototype.open;
                    var origSend = XMLHttpRequest.prototype.send;
                    XMLHttpRequest.prototype.open = function(method, url) {
                        this.__sxUrl = url || '';
                        return origOpen.apply(this, arguments);
                    };
                    XMLHttpRequest.prototype.send = function() {
                        this.addEventListener('load', function() {
                            try {
                                var txt = this.responseText;
                                if (txt && txt.length < 3000000 && /"\d+_\d+"/.test(txt)) {
                                    walkJsonForAirframes(JSON.parse(txt), '', '', 0, null);
                                    flushSyncedAirframes();
                                }
                                if (typeof window.__sxEnforceDispatchedCustomForm === 'function') {
                                    setTimeout(window.__sxEnforceDispatchedCustomForm, 65);
                                }
                            } catch (e) {}
                        });
                        return origSend.apply(this, arguments);
                    };
                } catch (e) {}
            }

            // 2. Scan Web Storage, Angular state, <select> airframe options, and /airframes table rows
            function scanDomAndStorage() {
                var pageBaseType = detectCurrentPageBaseType();

                try {
                    [window.localStorage, window.sessionStorage].forEach(function(store) {
                        if (!store) return;
                        for (var i = 0; i < store.length; i++) {
                            var k = store.key(i);
                            var v = store.getItem(k);
                            if (v && v.length < 2000000 && /\d+_\d+/.test(v)) {
                                try { walkJsonForAirframes(JSON.parse(v), k, '', 0, null); } catch (e) {}
                            }
                        }
                    });
                } catch (e) {}

                // Inspect <select> options with internal airframe IDs (strictly skipping community [credit: ...] & official presets)
                try {
                    var opts = document.querySelectorAll('option');
                    for (var i = 0; i < opts.length; i++) {
                        var op = opts[i];
                        var rawVal = normStr(op.value || op.getAttribute('ng-reflect-value') || '');
                        var val = rawVal.replace(/^\d+:\s*'?|'?$/g, '');
                        if (!isAfId(val) || OFFICIAL_PRESET_IDS[val]) continue;
                        var txt = normStr(op.textContent);
                        if (!txt || hasAuthorCreditTag(txt)) continue;
                        if (/^(?:default|standard\s+airframe|select\s+airframe)\b/i.test(txt)) continue;
                        var grp = op.parentElement && op.parentElement.tagName === 'OPTGROUP' ? normStr(op.parentElement.label) : '';
                        var isSavedGroup = /saved|custom|my\s+airframe|my\s+fleet|personal/i.test(grp);
                        var isCommunityOrDefaultGroup = !isSavedGroup && /default|community|addon|official|popular|standard/i.test(grp);
                        if (isCommunityOrDefaultGroup) continue;

                        var regFound = extractValidRegFromText(txt);
                        var btFound = '';
                        var cleanNoBrackets = txt.replace(/\[[^\]]*\]/g, ' ');
                        var parts = cleanNoBrackets.split(/[\s\-\u2013\u2014\(\)\[\]\|\/:]+/).filter(Boolean);
                        for (var p = 0; p < parts.length; p++) {
                            if (!btFound && looksLikeIcaoType(parts[p])) { btFound = parts[p].toUpperCase(); break; }
                        }
                        if (!btFound && grp) {
                            var gParts = grp.split(/[\s\-\(\)]+/).filter(Boolean);
                            for (var gp = 0; gp < gParts.length; gp++) {
                                if (looksLikeIcaoType(gParts[gp])) { btFound = gParts[gp].toUpperCase(); break; }
                            }
                        }
                        if (!btFound && pageBaseType) {
                            btFound = pageBaseType;
                        }
                        // Capture Saved Airframe options (in Saved optgroup OR flat airframe <select> without [credit: ...])
                        if (isSavedGroup || grp === '' || regFound) {
                            recordAirframe(val, btFound, regFound, txt, '', '');
                        }
                    }
                } catch (e) {}

                // Inspect /airframes page links, buttons, table rows & Angular component state
                try {
                    var sharedSeen = typeof WeakSet !== 'undefined' ? new WeakSet() : null;
                    var rows = document.querySelectorAll('tr, .airframe-row, .list-group-item, [class*="airframe"], [class*="fleet"]');
                    for (var r = 0; r < Math.min(rows.length, 400); r++) {
                        var rowEl = rows[r];
                        if (rowEl.__ngContext__) {
                            walkJsonForAirframes(rowEl.__ngContext__, '', '', 2, sharedSeen);
                        }
                        var rowIdCand = '';
                        var anchors = rowEl.querySelectorAll('a[href], [routerlink], [ng-reflect-router-link], [data-id]');
                        for (var aIdx = 0; aIdx < anchors.length && !rowIdCand; aIdx++) {
                            var attrBlob = [
                                anchors[aIdx].getAttribute('href') || '',
                                anchors[aIdx].getAttribute('routerlink') || '',
                                anchors[aIdx].getAttribute('ng-reflect-router-link') || '',
                                anchors[aIdx].getAttribute('data-id') || ''
                            ].join(' ');
                            var mAttr = attrBlob.match(/\b(\d{1,10}_\d{8,16})\b/);
                            if (mAttr && isAfId(mAttr[1]) && !OFFICIAL_PRESET_IDS[mAttr[1]]) {
                                rowIdCand = mAttr[1];
                            }
                        }
                        if (!rowIdCand) {
                            var html = rowEl.innerHTML || '';
                            var mId = html.match(/\b(\d{1,10}_\d{8,16})\b/);
                            if (mId && isAfId(mId[1]) && !OFFICIAL_PRESET_IDS[mId[1]]) {
                                rowIdCand = mId[1];
                            }
                        }
                        if (rowIdCand) {
                            var cells = rowEl.querySelectorAll('td, span, div, strong, b, a');
                            var bt = '', rg = '', lbl = [], skipCredit = false;
                            for (var c = 0; c < Math.min(cells.length, 20); c++) {
                                var ct = normStr(cells[c].textContent);
                                if (!ct || ct.length > 90) continue;
                                if (hasAuthorCreditTag(ct)) { skipCredit = true; break; }
                                if (!bt && looksLikeIcaoType(ct)) bt = ct.toUpperCase();
                                else if (!rg && looksLikeReg(ct)) rg = ct.toUpperCase();
                                else if (!rg) {
                                    var inlineRg = extractValidRegFromText(ct);
                                    if (inlineRg) rg = inlineRg;
                                }
                                if (ct.length >= 3 && ct !== bt && ct !== rg && !/^(edit|delete|share|dispatch|copy|options|actions|select|new\s+flight)$/i.test(ct)) {
                                    if (lbl.indexOf(ct) === -1) lbl.push(ct);
                                }
                            }
                            if (!skipCredit && (rg || bt)) {
                                recordAirframe(rowIdCand, bt || pageBaseType, rg, lbl.slice(0, 3).join(' - '), '', '');
                            }
                        }
                    }

                    // Priority scan of Angular main route/airframe components first (avoiding navbar exhaustion)
                    var priorityTargets = document.querySelectorAll('app-root, app-airframes, app-fleet, app-custom, app-options, app-dispatch, [class*="airframe"], main, form, table, select');
                    for (var pi = 0; pi < priorityTargets.length; pi++) {
                        var pEl = priorityTargets[pi];
                        if (pEl.__ngContext__ && typeof pEl.__ngContext__ === 'object') {
                            walkJsonForAirframes(pEl.__ngContext__, '', pageBaseType, 1, sharedSeen);
                        }
                        if (window.ng && typeof window.ng.getComponent === 'function') {
                            try {
                                var pComp = window.ng.getComponent(pEl);
                                if (pComp) walkJsonForAirframes(pComp, '', pageBaseType, 1, sharedSeen);
                            } catch (e) {}
                        }
                    }

                    // Only count & walk elements whose __ngContext__ is an actual Angular LView object/array
                    // (in Angular Ivy production builds, inner child nodes store a numeric index, not an LView)
                    var allEls = document.querySelectorAll('*');
                    var ngScanned = 0;
                    for (var ei = 0; ei < allEls.length && ngScanned < 220; ei++) {
                        var el = allEls[ei];
                        if (el.closest && el.closest('nav, header, footer')) continue;
                        var hasLViewObj = Boolean(el.__ngContext__ && typeof el.__ngContext__ === 'object');
                        var isCustomTag = Boolean(el.tagName && el.tagName.indexOf('-') !== -1);
                        if (hasLViewObj) {
                            walkJsonForAirframes(el.__ngContext__, '', pageBaseType, 1, sharedSeen);
                            ngScanned++;
                        }
                        if (isCustomTag && window.ng && typeof window.ng.getComponent === 'function') {
                            try {
                                var comp = window.ng.getComponent(el);
                                if (comp) {
                                    walkJsonForAirframes(comp, '', pageBaseType, 1, sharedSeen);
                                    ngScanned++;
                                }
                            } catch (e) {}
                        }
                    }
                } catch (e) {}
            }

            // 2b. Same-origin passive resource replay when page API calls finished before `loaded` injected our fetch/XHR hook
            function probeSameOriginAirframeEndpoints() {
                try {
                    if (Object.keys(window.__sxCollectedAirframes).length > 0) return Promise.resolve(0);
                    if (!window.performance || typeof performance.getEntriesByType !== 'function' || typeof window.fetch !== 'function') {
                        return Promise.resolve(0);
                    }
                    var origin = window.location.origin;
                    var entries = performance.getEntriesByType('resource') || [];
                    var candidates = [];
                    var seenUrl = {};
                    for (var i = 0; i < entries.length; i++) {
                        var u = normStr(entries[i] && entries[i].name);
                        if (!u || u.indexOf(origin) !== 0 || seenUrl[u] || window.__sxProbedUrls[u]) continue;
                        if (/\.(?:js|mjs|css|png|jpg|jpeg|gif|svg|webp|woff2?|ttf|eot|ico|map)(?:\?|$)/i.test(u)) continue;
                        if (/\/(?:api|system|ajax|data)\b|airframe|fleet|aircraft|user|init|options|dispatch\.php/i.test(u)) {
                            seenUrl[u] = true;
                            candidates.push(u);
                        }
                    }
                    candidates = candidates.slice(0, 4);
                    if (!candidates.length) return Promise.resolve(0);
                    var jobs = candidates.map(function(targetUrl) {
                        window.__sxProbedUrls[targetUrl] = true;
                        return new Promise(function(resolve) {
                            var done = false;
                            var finish = function() { if (!done) { done = true; resolve(); } };
                            var ctrl = (typeof AbortController !== 'undefined') ? new AbortController() : null;
                            var tId = setTimeout(function() {
                                try { if (ctrl) ctrl.abort(); } catch (e) {}
                                finish();
                            }, 1300);
                            var opts = { credentials: 'include', cache: 'force-cache' };
                            if (ctrl) opts.signal = ctrl.signal;
                            window.fetch(targetUrl, opts).then(function(r) {
                                if (!r || !r.ok) return '';
                                return r.text();
                            }).then(function(txt) {
                                if (txt && txt.length < 3000000 && /"\d+_\d+"/.test(txt)) {
                                    try { walkJsonForAirframes(JSON.parse(txt), '', '', 0, null); } catch (e) {}
                                }
                            }).catch(function() {}).then(function() {
                                clearTimeout(tId);
                                finish();
                            });
                        });
                    });
                    return Promise.all(jobs).then(function() {
                        return Object.keys(window.__sxCollectedAirframes).length;
                    });
                } catch (e) {
                    return Promise.resolve(0);
                }
            }

            function flushSyncedAirframes(forcePush) {
                var list = Object.keys(window.__sxCollectedAirframes).map(function(k) { return window.__sxCollectedAirframes[k]; });
                if (!list.length) return Promise.resolve(0);
                var sig = list.map(function(x) { return x.airframe_id + ':' + x.reg + ':' + x.base_type; }).sort().join('|');
                if (!forcePush && sig === window.__sxLastPushedSig) return Promise.resolve(list.length);
                window.__sxLastPushedSig = sig;
                var badge = document.getElementById('sceneryx-sb-sync-badge');
                if (badge) {
                    if (IS_FR) {
                        badge.textContent = list.length + ' cellule' + (list.length > 1 ? 's' : '') + ' synchronisée' + (list.length > 1 ? 's' : '');
                    } else {
                        badge.textContent = SYNC_ONLY
                            ? (list.length + ' saved airframe' + (list.length > 1 ? 's' : '') + ' synced')
                            : (list.length + ' airframe' + (list.length > 1 ? 's' : '') + ' synced');
                    }
                    badge.style.color = '#38BDF8';
                    badge.style.display = 'inline-flex';
                }
                if (window.pywebview && window.pywebview.api && window.pywebview.api.sync_saved_airframes) {
                    try {
                        return Promise.resolve(window.pywebview.api.sync_saved_airframes(JSON.stringify(list))).then(function() {
                            return list.length;
                        }, function() {
                            return list.length;
                        });
                    } catch (e) {
                        return Promise.resolve(list.length);
                    }
                }
                return Promise.resolve(list.length);
            }
            window.__sxFlushAirframesNow = function(force) {
                try {
                    scanDomAndStorage();
                    return flushSyncedAirframes(Boolean(force));
                } catch (e) {
                    return Promise.resolve(0);
                }
            };

            // 3. Render clean flat matte docked bottom Scenery X bar (zero floating box-in-box, zero glass/glow)
            //    IMPORTANT UX GUARD: When planning a flight (!SYNC_ONLY), NEVER show the
            //    return/import bar while still on /options/custom BEFORE clicking "Generate Flight"!
            //    Reveal it automatically the instant SimBrief reaches /briefing after OFP generation.
            var FROM_DISPATCH = __FROM_DISPATCH_FLAG__;
            function isSimBriefOfpGeneratedPage() {
                var p = String(window.location.pathname || '').toLowerCase();
                return p.indexOf('/briefing') !== -1;
            }

            var existingBar = document.getElementById('sceneryx-sb-import-bar');
            if (existingBar && (existingBar.getAttribute('data-sync-only') !== String(SYNC_ONLY) || existingBar.getAttribute('data-from-dispatch') !== String(FROM_DISPATCH))) {
                existingBar.remove();
                existingBar = null;
            }
            if (!existingBar && document.body) {
                var bar = document.createElement('div');
                bar.id = 'sceneryx-sb-import-bar';
                bar.setAttribute('data-sync-only', String(SYNC_ONLY));
                bar.setAttribute('data-from-dispatch', String(FROM_DISPATCH));
                bar.style.cssText = 'position:fixed;left:0;right:0;bottom:0;height:44px;z-index:2147483647;display:none;align-items:center;justify-content:space-between;gap:12px;padding:0 16px;background:#0F172A;border-top:1px solid #253046;box-shadow:none;font-family:Inter,system-ui,-apple-system,Segoe UI,Roboto,sans-serif;user-select:none;box-sizing:border-box;';

                var syncBadge = document.createElement('span');
                syncBadge.id = 'sceneryx-sb-sync-badge';
                syncBadge.style.cssText = 'display:inline-flex;align-items:center;background:transparent;border:none;padding:0;color:#94A3B8;font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:11px;font-weight:700;letter-spacing:0.02em;white-space:nowrap;';
                syncBadge.textContent = SYNC_ONLY
                    ? (IS_FR ? 'Synchro auto active | modifications sauvegardées automatiquement' : 'Auto-sync active | edits save automatically on close')
                    : (IS_FR ? 'OFP SimBrief prêt' : 'SimBrief OFP ready');
                bar.appendChild(syncBadge);

                var btn = document.createElement('button');
                btn.id = 'sceneryx-sb-primary-btn';
                btn.type = 'button';
                if (SYNC_ONLY) {
                    btn.textContent = IS_FR ? 'SYNCHRO & FERMER' : 'SYNC & CLOSE';
                    btn.title = IS_FR
                        ? 'Synchroniser vos cellules SimBrief dans Mon Hangar et fermer'
                        : 'Sync your SimBrief Saved Airframes into My Hangar and close';
                } else if (FROM_DISPATCH) {
                    btn.textContent = IS_FR ? 'RETOUR AU DISPATCH' : 'RETURN TO DISPATCH';
                    btn.title = IS_FR
                        ? 'Fermer SimBrief et importer l\'OFP généré dans Smart Dispatch'
                        : 'Close SimBrief and import your generated OFP & Alternate into Smart Dispatch';
                } else {
                    btn.textContent = IS_FR ? 'IMPORTER OFP' : 'IMPORT OFP';
                    btn.title = IS_FR
                        ? 'Fermer SimBrief et importer l\'OFP généré dans SceneryX'
                        : 'Close SimBrief and import your generated OFP into Scenery X';
                }
                btn.style.cssText = 'height:30px;padding:0 14px;background:#0EA5E9;color:#0B0D11;border:1px solid #0EA5E9;border-radius:4px;box-shadow:none;font-family:ui-monospace,SFMono-Regular,Consolas,monospace;font-size:11px;font-weight:800;letter-spacing:0.05em;cursor:pointer;text-transform:uppercase;white-space:nowrap;';
                btn.onmouseenter = function() { if (!btn.disabled) { btn.style.background = '#38BDF8'; btn.style.borderColor = '#38BDF8'; btn.style.color = '#0B0D11'; } };
                btn.onmouseleave = function() { if (!btn.disabled) { btn.style.background = '#0EA5E9'; btn.style.borderColor = '#0EA5E9'; btn.style.color = '#0B0D11'; } };
                btn.onclick = function() {
                    if (btn.disabled) return;
                    btn.disabled = true;
                    btn.style.opacity = '0.75';
                    btn.style.cursor = 'wait';
                    try {
                        if (window.__sxSbPassiveSyncTimer) { clearInterval(window.__sxSbPassiveSyncTimer); window.__sxSbPassiveSyncTimer = null; }
                        if (window.__sxSbRouteWatcher) { clearInterval(window.__sxSbRouteWatcher); window.__sxSbRouteWatcher = null; }
                    } catch (e) {}

                    if (SYNC_ONLY) {
                        btn.textContent = IS_FR ? 'SYNCHRO...' : 'SYNCING...';
                        var closedOnce = false;
                        var triggerClose = function() {
                            if (closedOnce) return;
                            closedOnce = true;
                            btn.textContent = IS_FR ? 'FERMETURE...' : 'CLOSING...';
                            if (window.pywebview && window.pywebview.api && window.pywebview.api.close_sync_window) {
                                try { window.pywebview.api.close_sync_window(); } catch (e) {}
                            } else {
                                try { window.close(); } catch (e) {}
                            }
                        };
                        // Guaranteed safety ceiling so Sync & Close can NEVER hang
                        setTimeout(triggerClose, 2000);
                        try {
                            scanDomAndStorage();
                            var prep = (Object.keys(window.__sxCollectedAirframes).length === 0)
                                ? probeSameOriginAirframeEndpoints()
                                : Promise.resolve(0);
                            Promise.resolve(prep).then(function() {
                                return flushSyncedAirframes(true);
                            }).then(triggerClose, triggerClose);
                        } catch (e) {
                            triggerClose();
                        }
                    } else {
                        btn.textContent = FROM_DISPATCH
                            ? (IS_FR ? 'RETOUR...' : 'RETURNING...')
                            : (IS_FR ? 'IMPORT...' : 'IMPORTING...');
                        try {
                            scanDomAndStorage();
                            flushSyncedAirframes(true);
                        } catch (e) {}
                        if (window.pywebview && window.pywebview.api && window.pywebview.api.import_ofp_and_close) {
                            try { window.pywebview.api.import_ofp_and_close(); } catch (e) {}
                        } else {
                            try { window.close(); } catch (e) {}
                        }
                    }
                };
                bar.appendChild(btn);
                document.body.appendChild(bar);
            }

            function syncSimBriefBarVisibility() {
                var b = document.getElementById('sceneryx-sb-import-bar');
                if (!b) return;
                if (SYNC_ONLY || isSimBriefOfpGeneratedPage()) {
                    b.style.display = 'flex';
                    if (document.body) document.body.style.paddingBottom = '48px';
                } else {
                    b.style.display = 'none';
                    if (document.body) document.body.style.paddingBottom = '';
                }
            }
            syncSimBriefBarVisibility();
            if (!window.__sxSbRouteWatcher) {
                window.__sxSbRouteWatcher = setInterval(syncSimBriefBarVisibility, 350);
            }
            if (SYNC_ONLY && !window.__sxSbPassiveSyncTimer) {
                window.__sxSbPassiveSyncTimer = setInterval(function() {
                    if (typeof window.__sxFlushAirframesNow === 'function') {
                        window.__sxFlushAirframesNow(false);
                    }
                }, 1800);
            }

            // 4. One-time initial hydration guard on /options/custom so SimBrief's stale server draft (e.g. A321)
            //    or async preset XHR ('G-FENX') never overrides the dispatched basetype, airframe ID, reg, or selcal.
            function cleanSbSelectVal(v) {
                return normStr(v).replace(/^\d+:\s*'?|'?$/g, '');
            }
            function setAngularFormValue(el, newVal) {
                if (!el) return;
                try {
                    var proto = el.tagName === 'SELECT' ? window.HTMLSelectElement.prototype : window.HTMLInputElement.prototype;
                    var desc = proto ? Object.getOwnPropertyDescriptor(proto, 'value') : null;
                    if (desc && typeof desc.set === 'function') {
                        desc.set.call(el, newVal);
                    } else {
                        el.value = newVal;
                    }
                } catch (e) {
                    el.value = newVal;
                }
                try {
                    el.dispatchEvent(new Event('input', { bubbles: true }));
                    el.dispatchEvent(new Event('change', { bubbles: true }));
                } catch (e) {}
            }

            function enforceDispatchedAircraftOnCustomForm() {
                if (SYNC_ONLY) return;
                var pathLow = String(window.location.pathname || '').toLowerCase();
                if (pathLow.indexOf('/options/custom') === -1) return;
                var searchKey = String(window.location.search || '');
                if (!searchKey) return;

                if (!window.__sxCustomHydrationState || window.__sxCustomHydrationState.key !== searchKey) {
                    window.__sxCustomHydrationState = {
                        key: searchKey,
                        startedAt: Date.now(),
                        userTouched: false
                    };
                }
                var hyd = window.__sxCustomHydrationState;
                if (hyd.userTouched || (Date.now() - hyd.startedAt) > 4200) return;

                if (!window.__sxUserTouchGuardBound) {
                    window.__sxUserTouchGuardBound = true;
                    var markUserTouch = function(ev) {
                        if (!ev || !ev.isTrusted) return;
                        var t = ev.target;
                        if (t && t.closest && t.closest('#sceneryx-sb-import-bar')) return;
                        if (t && /^(INPUT|SELECT|TEXTAREA|OPTION)$/i.test(t.tagName || '')) {
                            if (window.__sxCustomHydrationState) {
                                window.__sxCustomHydrationState.userTouched = true;
                            }
                        }
                    };
                    document.addEventListener('pointerdown', markUserTouch, true);
                    document.addEventListener('keydown', markUserTouch, true);
                }

                var qp;
                try { qp = new URLSearchParams(searchKey); } catch (e) { return; }
                var wantBt = normStr(qp.get('basetype')).toUpperCase();
                var wantType = normStr(qp.get('type'));
                var wantReg = normStr(qp.get('reg')).toUpperCase();
                var wantSelcal = normStr(qp.get('selcal')).toUpperCase().replace(/[^A-Z]/g, '').slice(0, 4);

                // Step A: Lock aircraft basetype (e.g. A320 vs stale A321/A319 draft)
                var btSel = document.querySelector('select[formcontrolname="basetype"], select#basetype, select[name="basetype"]');
                if (!btSel) {
                    var allSels = document.querySelectorAll('select');
                    for (var si = 0; si < allSels.length; si++) {
                        var candOpts = allSels[si].options;
                        if (!candOpts || candOpts.length < 8) continue;
                        var hits = 0;
                        for (var oi = 0; oi < Math.min(candOpts.length, 35); oi++) {
                            if (looksLikeIcaoType(cleanSbSelectVal(candOpts[oi].value))) hits++;
                        }
                        if (hits >= 5) { btSel = allSels[si]; break; }
                    }
                }
                if (wantBt && looksLikeIcaoType(wantBt) && btSel && btSel.options && btSel.options.length > 0) {
                    var curBt = cleanSbSelectVal(btSel.value).toUpperCase();
                    if (curBt !== wantBt) {
                        for (var bi = 0; bi < btSel.options.length; bi++) {
                            var optBt = cleanSbSelectVal(btSel.options[bi].value).toUpperCase();
                            var txtBt = normStr(btSel.options[bi].textContent).split(/[\s\-\u2013\u2014\(\)]+/)[0].toUpperCase();
                            if (optBt === wantBt || txtBt === wantBt) {
                                btSel.selectedIndex = bi;
                                setAngularFormValue(btSel, btSel.options[bi].value);
                                return;
                            }
                        }
                    }
                }

                // Step B: Lock airframe variant ID (e.g. 80_1709125568637 for Fenix A320 CFM)
                if (wantType) {
                    var typeSel = document.querySelector('select[formcontrolname="type"], select#type, select[name="type"], select[formcontrolname="airframe"], select#airframe');
                    if (!typeSel) {
                        var sels2 = document.querySelectorAll('select');
                        for (var s2 = 0; s2 < sels2.length; s2++) {
                            if (sels2[s2] === btSel) continue;
                            var o2 = sels2[s2].options;
                            if (!o2 || o2.length < 1) continue;
                            for (var j2 = 0; j2 < o2.length; j2++) {
                                var v2 = cleanSbSelectVal(o2[j2].value);
                                if (v2 === wantType || isAfId(v2)) { typeSel = sels2[s2]; break; }
                            }
                            if (typeSel) break;
                        }
                    }
                    if (typeSel && typeSel.options && typeSel.options.length > 0) {
                        var curTypeVal = cleanSbSelectVal(typeSel.value);
                        if (curTypeVal !== wantType) {
                            for (var ti = 0; ti < typeSel.options.length; ti++) {
                                var optTypeVal = cleanSbSelectVal(typeSel.options[ti].value);
                                if (optTypeVal === wantType || (wantType === wantBt && /^(default|none|)$/i.test(optTypeVal))) {
                                    if (typeSel.selectedIndex !== ti) {
                                        typeSel.selectedIndex = ti;
                                        setAngularFormValue(typeSel, typeSel.options[ti].value);
                                        return;
                                    }
                                    break;
                                }
                            }
                        }
                    }
                }

                // Step C: Restore registration (e.g. D-AIQR) & SELCAL (e.g. CPBS) if clobbered by preset default ('G-FENX')
                if (wantReg) {
                    var regEl = document.querySelector('input[formcontrolname="reg"], input#reg, input[name="reg"]');
                    if (regEl && normStr(regEl.value).toUpperCase() !== wantReg) {
                        setAngularFormValue(regEl, wantReg);
                    }
                }
                if (wantSelcal) {
                    var scEl = document.querySelector('input[formcontrolname="selcal"], input#selcal, input[name="selcal"]');
                    if (scEl && normStr(scEl.value).toUpperCase().replace(/[^A-Z]/g, '') !== wantSelcal) {
                        setAngularFormValue(scEl, wantSelcal);
                    }
                }
            }
            window.__sxEnforceDispatchedCustomForm = enforceDispatchedAircraftOnCustomForm;

            function runScanPass() {
                syncSimBriefBarVisibility();
                enforceDispatchedAircraftOnCustomForm();
                scanDomAndStorage();
                if (SYNC_ONLY && Object.keys(window.__sxCollectedAirframes).length === 0) {
                    probeSameOriginAirframeEndpoints().then(function() {
                        flushSyncedAirframes(false);
                    });
                } else {
                    flushSyncedAirframes(false);
                }
            }
            runScanPass();
            setTimeout(enforceDispatchedAircraftOnCustomForm, 380);
            setTimeout(runScanPass, 900);
            setTimeout(enforceDispatchedAircraftOnCustomForm, 1550);
            setTimeout(runScanPass, 2200);
            setTimeout(enforceDispatchedAircraftOnCustomForm, 3100);
            setTimeout(runScanPass, 4200);
        })();
        """.replace("__SYNC_ONLY_FLAG__", sync_only_flag).replace("__IS_FR_FLAG__", is_fr_flag).replace("__FROM_DISPATCH_FLAG__", "true" if bool(getattr(self, "_simbrief_from_dispatch", False)) else "false").replace("__OFFICIAL_PRESET_IDS__", official_ids_json).replace("__PUBLIC_AUTHOR_PREFIXES__", public_authors_json)
        try:
            sb_win.evaluate_js(js_code)
        except Exception:
            pass

    def open_embedded_simbrief(self, url, summary_title="", *args, **kwargs):
        """
        Opens SimBrief inside a compact, centered, resizable child window (1100 x 740 px)
        over the main Scenery X window (sharing persistent storage_path cookies so Navigraph
        stays logged in across sessions), without any fullscreen dark takeover.
        """
        if IS_LITE:
            return json.dumps({"status": "locked", "is_lite": True, "message": "SimBrief Dispatch is only available in SceneryX Pro."}, ensure_ascii=False)
        try:
            target_url = str(url or "").strip()
            if not target_url.startswith(("https://", "http://")):
                return json.dumps({"status": "error", "message": "Invalid SimBrief URL."})

            sync_only = bool(kwargs.get("sync_only", False))
            from_dispatch = bool(kwargs.get("from_dispatch", False))
            if not from_dispatch and args and isinstance(args[0], bool):
                from_dispatch = bool(args[0])
            self._simbrief_sync_only_mode = sync_only
            self._simbrief_from_dispatch = from_dispatch

            main_win = self._get_main_pywebview_window()
            win_w = 1100
            win_h = 740
            cx = None
            cy = None

            if main_win is not None:
                try:
                    mx = int(getattr(main_win, "x", 100) or 100)
                    my = int(getattr(main_win, "y", 80) or 80)
                    mw = int(getattr(main_win, "width", 1600) or 1600)
                    mh = int(getattr(main_win, "height", 960) or 960)
                    cx = max(20, mx + (mw - win_w) // 2)
                    cy = max(20, my + (mh - win_h) // 2)
                except Exception:
                    cx = None
                    cy = None

            if cx is None or cy is None:
                try:
                    if hasattr(webview, "screens") and webview.screens:
                        scr = webview.screens[0]
                        cx = max(20, (int(scr.width) - win_w) // 2)
                        cy = max(20, (int(scr.height) - 48 - win_h) // 2)
                except Exception:
                    pass

            clean_summary = str(summary_title).strip() if isinstance(summary_title, str) else ""
            win_title = f"SimBrief — {clean_summary}" if clean_summary else "SimBrief Dispatch — Scenery X"

            existing_win = getattr(self, "_simbrief_child_window", None)
            active_windows = list(getattr(webview, "windows", []) or [])
            if existing_win is not None and existing_win in active_windows:
                self._simbrief_notified_close = False
                try:
                    existing_win.set_title(win_title)
                except Exception:
                    pass
                try:
                    existing_win.show()
                    existing_win.restore()
                except Exception:
                    pass
                existing_win.load_url(target_url)
                threading.Timer(0.65, lambda: self._inject_simbrief_child_bridge(existing_win)).start()
                return json.dumps({"status": "ok", "reused": True}, ensure_ascii=False)

            parent_api = self

            class _SimBriefChildBridge:
                def import_ofp_and_close(self_inner):
                    return parent_api.close_embedded_simbrief(import_ofp=True)

                def close_sync_window(self_inner):
                    return parent_api.close_embedded_simbrief(import_ofp=False)

                def sync_saved_airframes(self_inner, airframes_json):
                    res = parent_api._notify_main_airframes_synced(airframes_json)
                    return json.dumps(res, ensure_ascii=False)

            sb_win = webview.create_window(
                title=win_title,
                url=target_url,
                js_api=_SimBriefChildBridge(),
                width=win_w,
                height=win_h,
                x=cx,
                y=cy,
                resizable=True,
                min_size=(820, 560),
                background_color="#0B0E14",
            )
            self._simbrief_child_window = sb_win
            self._simbrief_notified_close = False

            def _on_child_loaded():
                self._inject_simbrief_child_bridge(sb_win)

            def _on_child_closed():
                if getattr(self, "_simbrief_child_window", None) is sb_win:
                    self._simbrief_child_window = None
                if getattr(self, "_force_closing", False) or getattr(self, "_simbrief_notified_close", False):
                    return
                self._simbrief_notified_close = True
                is_sync_only = bool(getattr(self, "_simbrief_sync_only_mode", False))
                m_win = self._get_main_pywebview_window()
                if m_win is not None:
                    def _notify_main():
                        try:
                            if is_sync_only:
                                m_win.evaluate_js("window.loadHangarState && window.loadHangarState(false); window.onSimBriefChildWindowClosed && window.onSimBriefChildWindowClosed(false)")
                            else:
                                m_win.evaluate_js("window.onSimBriefChildWindowClosed && window.onSimBriefChildWindowClosed(true)")
                        except Exception as cb_err:
                            print(f"[SimBriefPopup] Main window callback notice: {cb_err}")
                    threading.Timer(0.15, _notify_main).start()

            sb_win.events.loaded += _on_child_loaded
            # IMPORTANT: Never call sb_win.evaluate_js() inside sb_win.events.closing!
            # WinForms FormClosing fires synchronously on the STA UI thread, so evaluate_js()
            # waiting on js_result_semaphore deadlocks the window ("Not Responding").
            sb_win.events.closed += _on_child_closed

            return json.dumps({"status": "ok", "reused": False}, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)}, ensure_ascii=False)

    def resize_embedded_simbrief(self, *args, **kwargs):
        """No-op kept for backward API compatibility (SimBrief now runs in its own resizable child window)."""
        return json.dumps({"status": "ok"})

    def reload_embedded_simbrief(self):
        """Reloads the active page inside the SimBrief child window."""
        try:
            sb_win = getattr(self, "_simbrief_child_window", None)
            if sb_win is not None and sb_win in (getattr(webview, "windows", []) or []):
                sb_win.evaluate_js("window.location.reload()")
            return json.dumps({"status": "ok"})
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)})

    def close_embedded_simbrief(self, import_ofp=True):
        """Closes the SimBrief child window cleanly off-RPC and hands off generated OFP or synced Airframes."""
        try:
            sb_win = getattr(self, "_simbrief_child_window", None)
            self._simbrief_child_window = None
            self._simbrief_notified_close = True
            is_sync_only = bool(getattr(self, "_simbrief_sync_only_mode", False))
            force_closing = bool(getattr(self, "_force_closing", False))

            # Defer destroy() onto a background timer so this js_api RPC returns cleanly to
            # WebView2 BEFORE WinForms tears down the child form & WebView2 controller.
            if sb_win is not None:
                def _destroy_child_safe():
                    try:
                        active_wins = list(getattr(webview, "windows", []) or [])
                        if sb_win in active_wins:
                            sb_win.destroy()
                    except Exception:
                        pass
                threading.Timer(0.08, _destroy_child_safe).start()

            if not force_closing:
                m_win = self._get_main_pywebview_window()
                if m_win is not None:
                    def _notify_main_safe():
                        try:
                            if import_ofp:
                                m_win.evaluate_js("window.onSimBriefChildWindowClosed && window.onSimBriefChildWindowClosed(true)")
                            elif is_sync_only:
                                m_win.evaluate_js("window.loadHangarState && window.loadHangarState(false); window.onSimBriefChildWindowClosed && window.onSimBriefChildWindowClosed(false)")
                        except Exception as cb_err:
                            print(f"[SimBriefPopup] Post-close callback notice: {cb_err}")
                    threading.Timer(0.24, _notify_main_safe).start()
            return json.dumps({"status": "ok"})
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)})

    def sync_active_dispatch_rotation(self, payload_json):
        """Synchronizes the active Desktop Dispatch rotation state into the MSFS In-Game Panel HTTP bridge."""
        if IS_LITE:
            return json.dumps({"status": "locked", "is_lite": True})
        try:
            import flight_remote_server
            data = json.loads(payload_json) if isinstance(payload_json, str) else payload_json
            flight_remote_server.update_dispatch_rotation_state(data)
            return json.dumps({"status": "ok"})
        except Exception as e:
            return json.dumps({"status": "error", "message": str(e)})

    def get_last_dispatch_selection(self):
        """Returns persisted Desktop Dispatch rotation from %APPDATA%\\SceneryX\\last_dispatch_selection.json."""
        if IS_LITE:
            return json.dumps({"status": "locked", "is_lite": True, "has_selection": False}, ensure_ascii=False)
        try:
            import flight_remote_server
            res = flight_remote_server.load_last_dispatch_selection()
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "has_selection": False, "message": str(e)}, ensure_ascii=False)

    def save_last_dispatch_selection(self, payload_json):
        """Atomically saves the user's current Dispatch rotation selection to last_dispatch_selection.json."""
        if IS_LITE:
            return json.dumps({"status": "locked", "is_lite": True, "saved": False}, ensure_ascii=False)
        try:
            import flight_remote_server
            data = json.loads(payload_json) if isinstance(payload_json, str) else payload_json
            res = flight_remote_server.save_last_dispatch_selection(data, sync_runtime=False)
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "saved": False, "message": str(e)}, ensure_ascii=False)

    def clear_last_dispatch_selection(self):
        """Explicitly wipes last_dispatch_selection.json when the user clicks CLEAR in Dispatch."""
        if IS_LITE:
            return json.dumps({"status": "locked", "is_lite": True, "deleted": False}, ensure_ascii=False)
        try:
            import flight_remote_server
            res = flight_remote_server.delete_last_dispatch_selection()
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"status": "error", "deleted": False, "message": str(e)}, ensure_ascii=False)

    def generate_dispatch_leg_ofp(self, leg_idx=0, overrides_json=None, rotation_snapshot_json=None):
        """Triggers background SimBrief OFP generation for a specific rotation leg from Desktop or Remote Bridge."""
        if IS_LITE:
            return json.dumps({"success": False, "status": "locked", "is_lite": True, "message": "SimBrief OFP generation is only available in SceneryX Pro."}, ensure_ascii=False)
        try:
            import flight_remote_server
            if rotation_snapshot_json:
                snap_data = json.loads(rotation_snapshot_json) if isinstance(rotation_snapshot_json, str) else rotation_snapshot_json
                if isinstance(snap_data, dict):
                    flight_remote_server.update_dispatch_rotation_state(snap_data)
            ov = {}
            if overrides_json:
                parsed_ov = json.loads(overrides_json) if isinstance(overrides_json, str) else overrides_json
                if isinstance(parsed_ov, dict):
                    ov = parsed_ov
            res = flight_remote_server.begin_dispatch_rotation_ofp_generation(req_idx=int(leg_idx or 0), raw_overrides=ov)
            return json.dumps(res, ensure_ascii=False)
        except Exception as e:
            return json.dumps({"success": False, "status": "error", "message": str(e)}, ensure_ascii=False)

    def _notify_desktop_bg_ofp_failed(self, leg_idx, err_msg):
        m_win = self._get_main_pywebview_window()
        if m_win is not None and not getattr(self, "_force_closing", False):
            try:
                safe_msg = json.dumps(str(err_msg or "SimBrief background generation failed."))
                m_win.evaluate_js(f"window.onRemoteRotationOfpFailed && window.onRemoteRotationOfpFailed({int(leg_idx)}, {safe_msg})")
            except Exception:
                pass

    def _fetch_live_simbrief_xml_meta(self):
        """Lightweight (<1s) check of the user's currently active SimBrief OFP timestamp & route pair."""
        try:
            import urllib.request
            import urllib.parse as _up
            st = get_settings()
            uid = str(st.get("simbrief_userid") or "").strip()
            uname = str(st.get("simbrief_username") or "").strip()
            if not uid and not uname:
                return {"has_account": False, "time_generated": 0, "orig": "", "dest": ""}
            q_str = f"userid={_up.quote(uid)}" if uid.isdigit() else f"username={_up.quote(uname or uid)}"
            url = f"https://www.simbrief.com/api/xml.fetcher.php?{q_str}&json=1"
            req = urllib.request.Request(url, headers={"User-Agent": "SceneryX/2.0"})
            with urllib.request.urlopen(req, timeout=3.0) as resp:
                raw = json.loads(resp.read().decode("utf-8", errors="ignore"))
            t_gen = int((raw.get("params") or {}).get("time_generated") or 0)
            orig = str((raw.get("origin") or {}).get("icao_code") or "").strip().upper()
            dest = str((raw.get("destination") or {}).get("icao_code") or "").strip().upper()
            return {"has_account": True, "time_generated": t_gen, "orig": orig, "dest": dest}
        except Exception:
            return {"has_account": True, "time_generated": 0, "orig": "", "dest": ""}

    def _run_background_rotation_leg_ofp(self, target_leg_idx=0, overrides=None):
        """
        Generates the requested Dispatch Rotation leg OFP silently in the background via a hidden,
        non-focus-stealing WebView2 worker (`hidden=True, focus=False`) sharing the user's persistent
        SimBrief session, verifies SimBrief's live XML API updated, and refreshes Scenery X + In-Game Panel.
        """
        import urllib.parse as _up
        from datetime import datetime, timezone, timedelta
        import flight_remote_server

        bg_win = None
        idx = int(target_leg_idx or 0)
        try:
            snap = flight_remote_server.get_dispatch_rotation_raw_state()
            legs = snap.get("legs") or []
            if not snap.get("has_rotation") or not legs:
                err_txt = "No active rotation in Scenery X."
                flight_remote_server.complete_dispatch_rotation_ofp_generation(0, False, err_txt)
                self._notify_desktop_bg_ofp_failed(0, err_txt)
                return

            idx = max(0, min(len(legs) - 1, int(target_leg_idx or 0)))
            lg = legs[idx]
            dep_icao = str(lg.get("dep_icao") or "").strip().upper()
            arr_icao = str(lg.get("arr_icao") or "").strip().upper()
            if not dep_icao or not arr_icao:
                err_txt = "Invalid route airports."
                flight_remote_server.complete_dispatch_rotation_ofp_generation(idx, False, err_txt)
                self._notify_desktop_bg_ofp_failed(idx, err_txt)
                return

            ov = dict(overrides) if isinstance(overrides, dict) else {}
            if not ov:
                stored_ov = (snap.get("leg_overrides") or {}).get(str(idx))
                if isinstance(stored_ov, dict):
                    ov = dict(stored_ov)

            airline_icao = str(lg.get("airline_icao") or "").strip().upper()
            flt_num = str(lg.get("flight_number") or "").strip()
            basetype = str(snap.get("basetype") or snap.get("icao_type") or "A320").strip().upper()
            sb_type = str(snap.get("simbrief_type") or basetype).strip()
            reg = str(snap.get("livery_registration") or "").strip()
            selcal = str(snap.get("livery_selcal") or "").strip().upper()
            time_mode = str(snap.get("time_mode") or "REAL").strip().upper()

            # Refresh live SimConnect Zulu clock & OOOI state first (never mutates frozen scheduled_std/sta)
            flight_remote_server.refresh_dispatch_rotation_live_clock()
            snap = flight_remote_server.get_dispatch_rotation_raw_state()
            legs = snap.get("legs") or []
            lg = legs[idx]

            ref_now, is_sim_clock, _sim_z_min, _ = flight_remote_server._resolve_sim_zulu_clock()
            months_en = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]
            fmt_sb_date = lambda dt_obj: f"{dt_obj.day:02d}{months_en[dt_obj.month - 1]}{str(dt_obj.year)[-2:]}"

            eobt_mode = str(ov.get("eobt_mode") or "").strip().upper()
            ov_hhmm = str(ov.get("dep_hhmm") or "").strip()
            ov_turn = ov.get("turnaround_mins")

            if eobt_mode == "CUSTOM" and ":" in ov_hhmm:
                hp, mp = ov_hhmm.split(":", 1)
                c_hh = max(0, min(23, int(hp)))
                c_mm = max(0, min(59, int(mp)))
                cand_dt = ref_now.replace(hour=c_hh, minute=c_mm, second=0, microsecond=0)
                if cand_dt < (ref_now - timedelta(hours=2)):
                    cand_dt = cand_dt + timedelta(days=1)
                dep_hh = f"{cand_dt.hour:02d}"
                dep_mm = f"{cand_dt.minute:02d}"
                dep_date = fmt_sb_date(cand_dt)
            elif eobt_mode in ("PLUS_30", "PLUS_45", "PLUS_60") or ov_turn is not None:
                mins_add = int(ov_turn) if ov_turn is not None else (30 if eobt_mode == "PLUS_30" else (60 if eobt_mode == "PLUS_60" else 45))
                t_dt = ref_now + timedelta(minutes=max(5, min(360, mins_add)))
                dep_hh = f"{t_dt.hour:02d}"
                dep_mm = f"{t_dt.minute:02d}"
                dep_date = fmt_sb_date(t_dt)
            else:
                # Default (SCHED / AUTO): realistic upcoming EOBT anchored on live MSFS SimConnect Zulu clock
                # Leg > 0 -> max(scheduled_std, current_sim_zulu + remaining_turnaround_or_25m)
                eobt_calc = flight_remote_server.compute_next_leg_simbrief_eobt(idx, state=snap)
                dep_hh = eobt_calc["dep_hh"]
                dep_mm = eobt_calc["dep_mm"]
                dep_date = eobt_calc["dep_date"]

            ov_altn = str(ov.get("altn") or "").strip().upper()
            ov_ci = str(ov.get("ci") or "").strip().upper()
            ov_fl = str(ov.get("fl") or "").strip().upper()

            q_params = {}
            if len(airline_icao) == 3:
                q_params["airline"] = airline_icao
            if flt_num:
                q_params["fltnum"] = flt_num
            if basetype:
                q_params["basetype"] = basetype
            if sb_type:
                q_params["type"] = sb_type
            if reg:
                q_params["reg"] = reg
            if selcal:
                q_params["selcal"] = selcal
            q_params["orig"] = dep_icao
            q_params["dest"] = arr_icao
            q_params["date"] = dep_date
            q_params["deph"] = dep_hh
            q_params["depm"] = dep_mm
            if ov_altn and ov_altn != "AUTO":
                q_params["altn"] = ov_altn
            if ov_ci and ov_ci != "AUTO" and ov_ci.isdigit():
                q_params["cruise"] = "CI"
                q_params["civalue"] = ov_ci
            if ov_fl and ov_fl != "AUTO" and ov_fl.isdigit():
                q_params["fl"] = ov_fl

            sb_url = f"https://dispatch.simbrief.com/options/custom?{_up.urlencode(q_params)}"
            baseline_meta = self._fetch_live_simbrief_xml_meta()
            baseline_ts = int(baseline_meta.get("time_generated") or 0)
            has_account = bool(baseline_meta.get("has_account", False))

            prev_bg = getattr(self, "_simbrief_bg_window", None)
            self._simbrief_bg_window = None
            if prev_bg is not None:
                try:
                    prev_bg.destroy()
                except Exception:
                    pass

            briefing_done_evt = threading.Event()
            auth_err = {"msg": ""}

            class _BgOfpBridge:
                def notify_ofp_briefing_reached(self_inner, href=""):
                    briefing_done_evt.set()
                    return "ok"

                def notify_login_required(self_inner, href=""):
                    auth_err["msg"] = "SimBrief sign-in required in Scenery X Desktop."
                    briefing_done_evt.set()
                    return "ok"

                def notify_simbrief_error(self_inner, err_text=""):
                    clean_err = str(err_text or "").strip() or "SimBrief returned a generation error."
                    auth_err["msg"] = clean_err
                    briefing_done_evt.set()
                    return "ok"

            # Off-screen frameless WebView2 worker (`hidden=False, focus=False, x=-16000, y=-16000`):
            # Keeps `document.visibilityState === 'visible'` so SimBrief's JS/AJAX engine runs unthrottled,
            # while WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE keeps it 100% invisible with zero MSFS focus theft.
            bg_win = webview.create_window(
                title="SceneryX Background SimBrief Worker",
                url=sb_url,
                js_api=_BgOfpBridge(),
                width=1080,
                height=740,
                x=-16000,
                y=-16000,
                frameless=True,
                hidden=False,
                focus=False,
                background_color="#0B0E14",
            )
            self._simbrief_bg_window = bg_win

            try:
                if getattr(bg_win, "native", None) is not None:
                    hwnd = int(bg_win.native.Handle.ToInt32())
                    if hwnd:
                        import ctypes as _ct
                        _u32 = _ct.windll.user32
                        cur_ex = _u32.GetWindowLongW(hwnd, -20)
                        # WS_EX_NOACTIVATE (0x08000000) | WS_EX_TOOLWINDOW (0x00000080) -> hidden from Taskbar & Alt-Tab
                        _u32.SetWindowLongW(hwnd, -20, cur_ex | 0x08000080)
            except Exception:
                pass

            driver_js = (
                r"""
            (function() {
                try {
                    var TARGET_ORIG = __TARGET_ORIG__;
                    var TARGET_DEST = __TARGET_DEST__;
                    if (!window.__sxBgStartTs) {
                        window.__sxBgStartTs = Date.now();
                    }
                    var elapsed = Date.now() - window.__sxBgStartTs;
                    var host = String(window.location.hostname || '').toLowerCase();
                    var path = String(window.location.pathname || '').toLowerCase();

                    if (host.indexOf('navigraph.com') !== -1 || /\/(login|signin|sso|auth)/i.test(path)) {
                        if (elapsed > 8500) {
                            if (window.pywebview && window.pywebview.api && window.pywebview.api.notify_login_required) {
                                window.pywebview.api.notify_login_required(window.location.href);
                            }
                            return 'login_required';
                        }
                        return 'sso_redirect_pending';
                    }

                    if (path.indexOf('/briefing') !== -1) {
                        if (window.pywebview && window.pywebview.api && window.pywebview.api.notify_ofp_briefing_reached) {
                            window.pywebview.api.notify_ofp_briefing_reached(window.location.href);
                        }
                        return 'briefing_reached';
                    }

                    // Surface any explicit SimBrief OFP generation error (#ofp-progress.invalid)
                    var ofpProg = document.getElementById('ofp-progress');
                    if (ofpProg && ofpProg.classList && ofpProg.classList.contains('invalid')) {
                        var stageEl = document.getElementById('ofp-stage-text');
                        var stageTxt = stageEl ? String(stageEl.textContent || '').replace(/\s+/g, ' ').trim() : '';
                        if (window.pywebview && window.pywebview.api && window.pywebview.api.notify_simbrief_error) {
                            window.pywebview.api.notify_simbrief_error(stageTxt || 'SimBrief rejected flight parameters.');
                        }
                        return 'ofp_error:' + stageTxt;
                    }

                    // Auto-confirm positive SimBrief notices (NEVER touch the 'Generating Flight Plan' Cancel dialog!)
                    var modalContainers = document.querySelectorAll('.modal.show, .modal.in, ngb-modal-window, .swal2-popup');
                    for (var mc = 0; mc < modalContainers.length; mc++) {
                        var mBox = modalContainers[mc];
                        var mBoxTxt = String(mBox.innerText || mBox.textContent || '');
                        if (/generating\s+flight\s+plan/i.test(mBoxTxt)) {
                            continue;
                        }
                        var modalBtns = mBox.querySelectorAll('button, a, [role="button"], .btn');
                        for (var m = 0; m < modalBtns.length; m++) {
                            var mb = modalBtns[m];
                            var mTxt = String(mb.textContent || '').replace(/\s+/g, ' ').trim();
                            if (!mb.disabled && /^(yes|continue|confirm|ok|proceed|overwrite|accept)\b/i.test(mTxt)) {
                                mb.click();
                                return 'modal_confirmed:' + mTxt;
                            }
                        }
                    }

                    var origEl = document.getElementById('orig');
                    var destEl = document.getElementById('dest');
                    var baseEl = document.getElementById('basetype');
                    var typeEl = document.getElementById('type');
                    var genEl = document.getElementById('options-generate');

                    if (!origEl || !destEl || (!genEl && typeof window.submit_ofp !== 'function')) {
                        var bodyTxt = String(document.body ? document.body.innerText : '');
                        if (elapsed > 12500 && /signed\s+out/i.test(bodyTxt)) {
                            if (window.pywebview && window.pywebview.api && window.pywebview.api.notify_login_required) {
                                window.pywebview.api.notify_login_required(window.location.href);
                            }
                            return 'signed_out';
                        }
                        return 'hydrating_dom';
                    }

                    var origVal = String(origEl.value || '').trim().toUpperCase();
                    var destVal = String(destEl.value || '').trim().toUpperCase();
                    if (origVal !== TARGET_ORIG || destVal !== TARGET_DEST) {
                        return 'hydrating_airports:' + origVal + '-' + destVal;
                    }

                    if (!window.__sxAirportsReadyTs) {
                        window.__sxAirportsReadyTs = Date.now();
                    }
                    var readyElapsed = Date.now() - window.__sxAirportsReadyTs;

                    // Ensure #type has a valid selected airframe/preset (graceful fallback if a saved airframe ID was deleted)
                    if (typeEl && !String(typeEl.value || '').trim() && typeEl.options && typeEl.options.length > 0 && readyElapsed >= 1500) {
                        for (var ti = 0; ti < typeEl.options.length; ti++) {
                            if (String(typeEl.options[ti].value || '').trim()) {
                                typeEl.selectedIndex = ti;
                                if (window.$ && typeof window.$ === 'function') {
                                    try { window.$(typeEl).trigger('change'); } catch (e) {}
                                }
                                break;
                            }
                        }
                    }

                    // Wait for SimBrief's route/alternate AJAX ($.xhrPool) to settle (or 4.2s max after airports match)
                    var xhrBusy = Boolean(window.$ && window.$.xhrPool && window.$.xhrPool.length > 0);
                    var routeEl = document.getElementById('route');
                    var altnEl = document.getElementById('altn');
                    var hasRouteOrAltn = Boolean(
                        (routeEl && String(routeEl.value || '').trim().length > 0) ||
                        (altnEl && String(altnEl.value || '').trim().length >= 3)
                    );
                    if ((xhrBusy || !hasRouteOrAltn) && readyElapsed < 4200) {
                        return 'calculating_route';
                    }

                    // Enforce explicit pilot turnaround overrides (ALTN / CI / FL) right after AJAX settles
                    var OV_ALTN = __OV_ALTN__;
                    var OV_CI = __OV_CI__;
                    var OV_FL = __OV_FL__;
                    function setSbField(el, val) {
                        if (!el) return;
                        try {
                            var proto = el.tagName === 'SELECT' ? window.HTMLSelectElement.prototype : window.HTMLInputElement.prototype;
                            var desc = proto ? Object.getOwnPropertyDescriptor(proto, 'value') : null;
                            if (desc && typeof desc.set === 'function') desc.set.call(el, val);
                            else el.value = val;
                        } catch (e) { el.value = val; }
                        try {
                            el.dispatchEvent(new Event('input', { bubbles: true }));
                            el.dispatchEvent(new Event('change', { bubbles: true }));
                        } catch (e) {}
                    }
                    if (OV_ALTN && OV_ALTN !== 'AUTO' && altnEl && String(altnEl.value || '').trim().toUpperCase() !== OV_ALTN) {
                        setSbField(altnEl, OV_ALTN);
                    }
                    if (OV_CI && OV_CI !== 'AUTO') {
                        var cmEl = document.querySelector('#cruisemode, select[name="cruisemode"], select[formcontrolname="cruisemode"]');
                        if (cmEl && String(cmEl.value || '').toUpperCase().indexOf('CI') === -1) {
                            setSbField(cmEl, 'CI');
                        }
                        var ciEl = document.querySelector('#civalue, input[name="civalue"], input[formcontrolname="civalue"], #cruisesub, input[name="cruisesub"]');
                        if (ciEl && String(ciEl.value || '').trim() !== OV_CI) {
                            setSbField(ciEl, OV_CI);
                        }
                    }
                    if (OV_FL && OV_FL !== 'AUTO') {
                        var flEl = document.querySelector('#fl, input[name="fl"], input[formcontrolname="fl"]');
                        if (flEl && String(flEl.value || '').trim() !== OV_FL) {
                            setSbField(flEl, OV_FL);
                        }
                    }

                    var lastClick = window.__sxBgGenClickedTs || 0;
                    if (lastClick > 0 && (Date.now() - lastClick) < 14000) {
                        return 'generating_in_flight';
                    }

                    if (typeof window.check_inputs === 'function' && !window.check_inputs()) {
                        return 'inputs_not_ready';
                    }

                    // SimBrief's Generate Flight control is `<div id="options-generate" onclick="submit_ofp()">`
                    window.__sxBgGenClickedTs = Date.now();
                    if (typeof window.submit_ofp === 'function') {
                        window.submit_ofp();
                        return 'called_submit_ofp:' + origVal + '-' + destVal;
                    }
                    if (genEl) {
                        genEl.click();
                        return 'clicked_options_generate:' + origVal + '-' + destVal;
                    }
                    return 'waiting_trigger';
                } catch (e) {
                    return 'err:' + e;
                }
            })();
            """
                .replace("__TARGET_ORIG__", json.dumps(dep_icao))
                .replace("__TARGET_DEST__", json.dumps(arr_icao))
                .replace("__OV_ALTN__", json.dumps(ov_altn))
                .replace("__OV_CI__", json.dumps(ov_ci))
                .replace("__OV_FL__", json.dumps(ov_fl))
            )

            started = time.time()
            verified_ok = False
            last_state_log = ""
            while (time.time() - started) < 45.0:
                if getattr(self, "_force_closing", False):
                    return
                try:
                    drv_state = bg_win.evaluate_js(driver_js)
                    if drv_state and str(drv_state) != last_state_log:
                        last_state_log = str(drv_state)
                        print(f"[BgSimBrief] Leg {idx + 1} ({dep_icao}-{arr_icao}) state: {last_state_log}")
                except Exception:
                    pass

                if auth_err["msg"]:
                    flight_remote_server.complete_dispatch_rotation_ofp_generation(idx, False, auth_err["msg"])
                    self._notify_desktop_bg_ofp_failed(idx, auth_err["msg"])
                    return

                if (time.time() - started) >= 2.8:
                    cur_meta = self._fetch_live_simbrief_xml_meta()
                    cur_ts = int(cur_meta.get("time_generated") or 0)
                    cur_orig = cur_meta.get("orig") or ""
                    cur_dest = cur_meta.get("dest") or ""
                    if cur_ts > baseline_ts and cur_orig == dep_icao and cur_dest == arr_icao:
                        verified_ok = True
                        break
                    if briefing_done_evt.is_set():
                        if not has_account or (cur_orig == dep_icao and cur_dest == arr_icao):
                            verified_ok = True
                            break

                briefing_done_evt.wait(0.95)

            if not verified_ok:
                timeout_msg = f"Timed out waiting for SimBrief OFP ({dep_icao} - {arr_icao}). Check SimBrief login in Scenery X."
                flight_remote_server.complete_dispatch_rotation_ofp_generation(idx, False, timeout_msg)
                self._notify_desktop_bg_ofp_failed(idx, timeout_msg)
                return

            # Refresh Scenery X's active SimBrief OFP cache & Blackbox flight plan immediately
            ofp_briefing = None
            try:
                raw_sb_json = self.fetch_simbrief("")
                parsed_sb = json.loads(raw_sb_json) if isinstance(raw_sb_json, str) else raw_sb_json
                if isinstance(parsed_sb, dict) and isinstance(parsed_sb.get("flight"), dict):
                    ofp_briefing = parsed_sb["flight"].get("ofp_briefing")
            except Exception:
                pass
            try:
                flight_perf_tracker.get_simbrief_flight_plan(force_refresh=True)
            except Exception:
                pass

            msg_ok = f"Leg {idx + 1} ({dep_icao} - {arr_icao}) OFP Active / Ready for Fenix, GSX & GateFinder Import"
            flight_remote_server.complete_dispatch_rotation_ofp_generation(
                idx,
                True,
                msg_ok,
                ofp_briefing=ofp_briefing,
            )

            m_win = self._get_main_pywebview_window()
            if m_win is not None and not getattr(self, "_force_closing", False):
                try:
                    ofp_js_arg = json.dumps(ofp_briefing) if isinstance(ofp_briefing, dict) else "null"
                    m_win.evaluate_js(f"window.onRemoteRotationOfpGenerated && window.onRemoteRotationOfpGenerated({idx}, {ofp_js_arg})")
                except Exception:
                    pass
        except Exception as e:
            print(f"[BgSimBrief] Error generating background OFP: {e}")
            try:
                import flight_remote_server as _frs
                err_s = f"SimBrief error: {e}"
                _frs.complete_dispatch_rotation_ofp_generation(idx, False, err_s)
                self._notify_desktop_bg_ofp_failed(idx, err_s)
            except Exception:
                pass
        finally:
            if getattr(self, "_simbrief_bg_window", None) is bg_win:
                self._simbrief_bg_window = None
            if bg_win is not None:
                try:
                    bg_win.destroy()
                except Exception:
                    pass




_SINGLE_INSTANCE_MUTEX = None

def ensure_single_instance():
    global _SINGLE_INSTANCE_MUTEX
    if sys.platform != 'win32' and os.name != 'nt':
        return True

    try:
        import ctypes
        ERROR_ALREADY_EXISTS = 183
        mutex_name = "SceneryX_SingleInstance_Mutex"
        _SINGLE_INSTANCE_MUTEX = ctypes.windll.kernel32.CreateMutexW(None, False, mutex_name)
        last_error = ctypes.windll.kernel32.GetLastError()

        if last_error == ERROR_ALREADY_EXISTS:
            # If triggered by MSFS exe.xml autostart while SceneryX is already open, exit silently
            if msfs_lifecycle.SCENERYX_AUTOSTART_ARG in sys.argv:
                if _SINGLE_INSTANCE_MUTEX:
                    ctypes.windll.kernel32.CloseHandle(_SINGLE_INSTANCE_MUTEX)
                    _SINGLE_INSTANCE_MUTEX = None
                return False

            # 1. Bring already running SceneryX window to front and restore if minimized
            hwnd = ctypes.windll.user32.FindWindowW(None, "SceneryX")
            if hwnd:
                SW_RESTORE = 9
                ctypes.windll.user32.ShowWindow(hwnd, SW_RESTORE)
                ctypes.windll.user32.SetForegroundWindow(hwnd)

            msg = "SceneryX is already running.\n\nOnly one instance of the application can run at a time."
            title = "SceneryX"

            # MB_OK (0x0) | MB_ICONWARNING (0x30) | MB_TOPMOST (0x40000) | MB_SETFOREGROUND (0x10000)
            MB_FLAGS = 0x00000000 | 0x00000030 | 0x00040000 | 0x00010000
            ctypes.windll.user32.MessageBoxW(hwnd or 0, msg, title, MB_FLAGS)

            if _SINGLE_INSTANCE_MUTEX:
                ctypes.windll.kernel32.CloseHandle(_SINGLE_INSTANCE_MUTEX)
                _SINGLE_INSTANCE_MUTEX = None
            return False
    except Exception as e:
        print("Single-instance check error:", e)

    return True


def main():
    # Headless CLI routines (used by uninstaller and automated fresh-user reset scripts)
    if any(arg in sys.argv for arg in ['--restore-defaults', '--restore-silent', '--uninstall-cleanup']):
        print("[SceneryX CLI] Headless rollback requested. Running non-destructive sim restoration...", flush=True)
        try:
            api = Api()
            print("[SceneryX CLI] 0/3 Restoring Community folder if quarantined in Safe Update Mode...", flush=True)
            try:
                flight_rig_optimizer.toggle_community_safe_update_mode(target_action="restore", force_when_running=True)
            except Exception as _e:
                print(f"[SceneryX CLI] Safe Update restore notice: {_e}", flush=True)
            print("[SceneryX CLI] 1/3 Restoring physical sceneries and Content.xml...", flush=True)
            api.restore_all_sceneries(full_reset=True)
            print("[SceneryX CLI] 2/3 Restoring original UserCfg.opt...", flush=True)
            api.restore_original_user_cfg()
            print("[SceneryX CLI] 3/3 Removing in-game toolbar panel from Community folder...", flush=True)
            api.uninstall_ingame_panel()
            try:
                msfs_lifecycle.sync_msfs_exe_xml(enable=False)
            except Exception as _ex:
                print(f"[SceneryX CLI] exe.xml cleanup notice: {_ex}", flush=True)
            print("[SceneryX CLI] Rollback finished successfully! Stock MSFS defaults restored.", flush=True)
        except Exception as e:
            print(f"[SceneryX CLI] Error during rollback: {e}", flush=True)
        os._exit(0)

    if '--setup-profiles' in sys.argv:
        print("[SceneryX CLI] Scanning rig hardware and calibrating standard profiles...", flush=True)
        try:
            appdata_dir = os.path.join(os.environ.get('APPDATA', ''), 'SceneryX')
            has_existing = os.path.exists(os.path.join(appdata_dir, 'settings.json'))
            flight_rig_optimizer.generate_default_rig_profiles(preserve_active=has_existing, missing_only=has_existing, apply_to_disk=False)
            flight_rig_optimizer.sync_hardware_profile_on_boot(apply_to_user_cfg=False)
            print("[SceneryX CLI] Standard profiles successfully generated.", flush=True)
        except Exception as e:
            print(f"[SceneryX CLI] Profile generation error: {e}", flush=True)
        os._exit(0)

    if not ensure_single_instance():
        sys.exit(0)

    base_dir = getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(__file__)))
    exe_dir = os.path.dirname(os.path.abspath(sys.executable)) if getattr(sys, 'frozen', False) else os.path.dirname(os.path.abspath(__file__))
    local_web = os.path.join(exe_dir, 'web')
    if os.path.exists(os.path.join(local_web, 'index.html')):
        web_dir = local_web
    elif os.path.exists(os.path.join(base_dir, 'web', 'index.html')):
        web_dir = os.path.join(base_dir, 'web')
    else:
        web_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'web')
    html_file = os.path.join(web_dir, 'index.html')

    # Dynamically detect monitor resolution & center the window in the usable workspace
    init_width = 1760
    init_height = 1020
    init_x = None
    init_y = None
    try:
        if hasattr(webview, 'screens') and webview.screens:
            primary_screen = webview.screens[0]
            if hasattr(primary_screen, 'width') and hasattr(primary_screen, 'height'):
                sw = primary_screen.width
                sh = primary_screen.height
                
                # Proportional sizing: 84% width, 86% usable height (minus ~48px taskbar)
                init_width = max(1280, min(int(sw * 0.84), 2560))
                usable_height = max(700, sh - 48)
                init_height = max(800, min(int(usable_height * 0.86), 1400))
                
                # Pixel-perfect centering on the primary desktop workspace
                init_x = max(0, (sw - init_width) // 2)
                init_y = max(15, (usable_height - init_height) // 2)
    except Exception as e:
        print("Screen resolution detection fallback:", e)

    api = Api()
    base_dir = getattr(sys, '_MEIPASS', os.path.dirname(os.path.abspath(__file__)))
    icon_path = os.path.join(base_dir, 'icon.ico')
    if not os.path.exists(icon_path):
        icon_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'icon.ico')

    # Initialisation du collecteur de bugs et traces d'exception
    try:
        flight_bug_reporter.init_bug_reporter()
    except Exception as e:
        print(f"[BugReporter] Initialization warning: {e}")

    # Ensure aircraft, liveries and core utilities are 100% active in Content.xml on startup
    try:
        sanitize_msfs_content_xml()
    except Exception as e:
        print(f"[Sanitize] Startup check warning: {e}")

    # Recover any pending or orphaned scenery isolation from a previous session / crash (if MSFS is closed)
    try:
        api.check_startup_orphaned_isolation()
    except Exception as e:
        print(f"[AutoRestore] Startup recovery warning: {e}")

    # Read-only hardware refresh & orphan benchmark recovery on startup (PRO Edition only)
    if not IS_LITE:
        try:
            flight_rig_optimizer.sync_hardware_profile_on_boot(apply_to_user_cfg=False)
        except Exception as e:
            print(f"[Optimizer] Startup hardware/profile sync warning: {e}")

        try:
            import flight_perf_tracker
            flight_perf_tracker.recover_orphan_benchmarks()
        except Exception as e:
            print(f"[Telemetry] Startup orphan benchmark check warning: {e}")

    # Automatically refresh installed In-Game Panel in Community folders on Pro startup
    if not IS_LITE:
        try:
            for c_path in api._get_all_community_paths():
                target_panel_dir = os.path.join(c_path, "sceneryx-ingame-panel")
                legacy_panel_dir = os.path.join(c_path, "wildbill75-sceneryx")
                if os.path.exists(os.path.join(target_panel_dir, "manifest.json")) or os.path.exists(os.path.join(legacy_panel_dir, "manifest.json")):
                    api.install_ingame_panel()
                    break
        except Exception as e:
            print(f"[InGamePanel] Startup auto-refresh notice: {e}")

    # Keep MSFS exe.xml Path self-healed on frozen startup if user enabled Launch with MSFS
    if getattr(sys, "frozen", False):
        try:
            st_boot = get_settings()
            if bool(st_boot.get("launch_with_msfs", False)):
                msfs_lifecycle.sync_msfs_exe_xml(enable=True)
        except Exception as e:
            print(f"[Lifecycle] Startup exe.xml refresh notice: {e}")

    # Start Simulator Lifecycle Monitor:
    # - Triggers pending_auto_restore after MSFS RUNNING -> STOPPED (+2.5s file-lock grace delay)
    # - Auto-closes Scenery X only when `close_with_msfs` is ON
    lifecycle_monitor = msfs_lifecycle.SimulatorLifecycleMonitor(
        is_sim_running_fn=api._is_sim_running_guard,
        get_close_setting_fn=lambda: bool(get_settings().get("close_with_msfs", False)),
        on_graceful_exit_fn=api.graceful_auto_close_after_msfs,
        poll_interval_sec=3.0,
        on_sim_stopped_fn=api.on_msfs_stopped_cleanup,
        stop_settle_delay_sec=2.5,
    )
    api._lifecycle_monitor = lifecycle_monitor
    lifecycle_monitor.start()

    # 1. Main Application Window (Master window, initialized hidden during splash phase)
    window = webview.create_window(
        title='SceneryX',
        url=html_file,
        js_api=api,
        width=init_width,
        height=init_height,
        x=init_x,
        y=init_y,
        min_size=(1280, 800),
        background_color='#0b0f19',
        hidden=True
    )
    api._window = window
    Api._main_window_instance = window

    # 2. Standalone Splash Window (Child window: 640x400, frameless, centered, on top)
    splash_width = 640
    splash_height = 400
    splash_x = None
    splash_y = None
    if 'sw' in locals() and 'sh' in locals() and sw and sh:
        splash_x = max(0, (sw - splash_width) // 2)
        splash_y = max(0, (sh - splash_height) // 2)

    splash_html_file = os.path.join(web_dir, 'splash.html')
    splash_api = SplashApi(shared_splash_state)

    global splash_window
    splash_window = webview.create_window(
        title='SceneryX',
        url=splash_html_file,
        js_api=splash_api,
        width=splash_width,
        height=splash_height,
        x=splash_x,
        y=splash_y,
        frameless=True,
        on_top=True,
        background_color='#0b0f19'
    )

    # Safety watchdog to guarantee main window reveals even if JS execution is interrupted
    def _safety_watchdog():
        time.sleep(25.0)
        global splash_window
        if splash_window is not None:
            print("[Watchdog] Safety reveal: closing splash and revealing main window...")
            finish_splash_and_reveal_main()

    import threading
    threading.Thread(target=_safety_watchdog, daemon=True).start()

    tray_icon = None

    def on_closing():
        global splash_window
        if splash_window:
            try:
                splash_window.destroy()
            except Exception:
                pass
            splash_window = None
        if getattr(api, '_force_closing', False):
            if tray_icon:
                try:
                    tray_icon.stop()
                except Exception:
                    pass
            sb_child = getattr(api, "_simbrief_child_window", None)
            api._simbrief_child_window = None
            if sb_child is not None:
                try:
                    sb_child.destroy()
                except Exception:
                    pass
            sb_bg = getattr(api, "_simbrief_bg_window", None)
            api._simbrief_bg_window = None
            if sb_bg is not None:
                try:
                    sb_bg.destroy()
                except Exception:
                    pass
            try:
                import flight_perf_tracker
                if flight_perf_tracker.BLACKBOX.is_running:
                    print("[Telemetry] Force closing: suspending blackbox session for resume...")
                    flight_perf_tracker.BLACKBOX.suspend_for_resume()
            except Exception:
                pass
            try:
                import flight_remote_server
                flight_remote_server.stop_remote_server()
            except Exception:
                pass
            return True

        st = get_settings()
        close_action = st.get('close_action', 'quit')
        if close_action == 'minimize_to_tray':
            try:
                window.hide()
            except Exception as e:
                print(f"[Tray] Hide window error: {e}")
            return False

        if IS_LITE:
            api._force_closing = True
            api._shutdown_child_windows_and_services()
            return True

        # Intercept close (X) whenever an uncompleted rotation is in progress -> Flat Matte Exit Guard Modal
        try:
            import flight_remote_server
            rot_guard = flight_remote_server.get_active_uncompleted_rotation_summary()
            if isinstance(rot_guard, dict) and rot_guard.get("has_active_rotation"):
                import threading
                payload_js = json.dumps(rot_guard, ensure_ascii=False)
                threading.Timer(
                    0.05,
                    lambda: window.evaluate_js(f"window.promptRotationExitGuardModal && window.promptRotationExitGuardModal({payload_js})")
                ).start()
                return False
        except Exception as rg_err:
            print(f"[ExitGuard] Active rotation check notice: {rg_err}")

        sim_running = False
        try:
            sim_running = bool(api._is_sim_running_guard())
        except Exception:
            sim_running = False

        iso_info = api._get_active_isolation_info()
        if sim_running:
            # Case B: MSFS IS RUNNING — never mutate scenery folders; show flat matte confirmation modal
            has_iso_js = 'true' if iso_info["has_any_isolation"] else 'false'
            iso_cnt_js = int(iso_info["disabled_count"] or 0)
            import threading
            threading.Timer(
                0.05,
                lambda: window.evaluate_js(f"window.promptClosingSimRunning && window.promptClosingSimRunning({has_iso_js}, {iso_cnt_js})")
            ).start()
            return False

        # Case A: MSFS is NOT running
        try:
            import flight_perf_tracker
            if flight_perf_tracker.BLACKBOX.is_running:
                import threading
                threading.Timer(0.05, lambda: window.evaluate_js('promptClosingActiveMonitoring()')).start()
                return False
        except Exception:
            pass

        # Silent automatic scenery restore before terminating (zero popups!)
        if iso_info["has_any_isolation"] or iso_info["pending_auto_restore"]:
            try:
                api._perform_silent_auto_restore(reason="app_exit", skip_rescan=True)
            except Exception as ar_err:
                print(f"[AutoRestore] Silent exit restore warning: {ar_err}")

        api._force_closing = True
        api._shutdown_child_windows_and_services()
        return True

    window.events.closing += on_closing

    # Start Micro HTTP REST Server for In-Game Toolbar Panel (PRO Edition only)
    if not IS_LITE:
        try:
            import flight_remote_server
            flight_remote_server.load_persisted_active_rotation_if_any()
            flight_remote_server.set_dispatch_bg_ofp_callback(api._run_background_rotation_leg_ofp)
            flight_remote_server.start_remote_server()
        except Exception as e:
            print(f"[RemoteServer] Startup error: {e}")

    # Initialize System Tray Icon (pystray)
    try:
        import pystray
        from PIL import Image

        tray_image = None
        if os.path.exists(icon_path):
            try:
                tray_image = Image.open(icon_path)
            except Exception as e:
                print(f"[Tray] Image load error: {e}")

        if tray_image:
            def on_tray_show(icon, item):
                try:
                    if window:
                        window.show()
                        window.restore()
                except Exception as e:
                    print(f"[Tray] Show error: {e}")
                bring_window_to_front("SceneryX")

            def on_tray_quit(icon, item):
                sim_running = False
                try:
                    sim_running = bool(api._is_sim_running_guard())
                except Exception:
                    sim_running = False

                iso_info = api._get_active_isolation_info()
                if sim_running:
                    on_tray_show(icon, item)
                    has_iso_js = 'true' if iso_info["has_any_isolation"] else 'false'
                    iso_cnt_js = int(iso_info["disabled_count"] or 0)
                    import threading
                    threading.Timer(
                        0.1,
                        lambda: window.evaluate_js(f"window.promptClosingSimRunning && window.promptClosingSimRunning({has_iso_js}, {iso_cnt_js})")
                    ).start()
                    return

                try:
                    import flight_perf_tracker
                    if flight_perf_tracker.BLACKBOX.is_running:
                        on_tray_show(icon, item)
                        import threading
                        threading.Timer(0.1, lambda: window.evaluate_js('promptClosingActiveMonitoring()')).start()
                        return
                except Exception:
                    pass

                if iso_info["has_any_isolation"] or iso_info["pending_auto_restore"]:
                    try:
                        api._perform_silent_auto_restore(reason="tray_quit", skip_rescan=True)
                    except Exception as ar_err:
                        print(f"[AutoRestore] Tray quit silent restore warning: {ar_err}")

                try:
                    api._force_closing = True
                    api._shutdown_child_windows_and_services()
                except Exception:
                    pass
                try:
                    if window:
                        window.destroy()
                except Exception:
                    pass
                import os
                os._exit(0)

            tray_menu = pystray.Menu(
                pystray.MenuItem('Show SceneryX', on_tray_show, default=True),
                pystray.MenuItem('Quit', on_tray_quit)
            )
            tray_icon = pystray.Icon('SceneryX', tray_image, 'SceneryX', tray_menu)
            api._tray_icon = tray_icon
            api._on_tray_show = on_tray_show
            api._on_tray_quit = on_tray_quit

            import threading
            def run_tray():
                try:
                    tray_icon.run()
                except Exception as e:
                    print(f"[Tray] Tray loop error: {e}")

            tray_thread = threading.Thread(target=run_tray, daemon=True)
            tray_thread.start()
    except Exception as e:
        print(f"[Tray] Init error: {e}")

    cache_dir = os.path.join(USER_DATA_DIR, 'web_cache')
    os.makedirs(cache_dir, exist_ok=True)
    try:
        import shutil
        for sub in ['EBWebView/Default/Cache', 'EBWebView/Default/Code Cache']:
            sub_path = os.path.join(cache_dir, os.path.normpath(sub))
            if os.path.exists(sub_path):
                shutil.rmtree(sub_path, ignore_errors=True)
    except Exception as e:
        print(f"[Cache] Disk cache clean warning: {e}")

    if os.path.exists(icon_path):
        webview.start(debug=False, private_mode=False, storage_path=cache_dir, icon=icon_path)
    else:
        webview.start(debug=False, private_mode=False, storage_path=cache_dir)

if __name__ == '__main__':
    main()
