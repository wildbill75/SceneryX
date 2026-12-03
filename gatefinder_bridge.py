import ctypes
import ctypes.wintypes
import os
import subprocess
import sys
import xml.etree.ElementTree as ET

try:
    import winreg
except ImportError:
    winreg = None

import msfs_lifecycle


GATEFINDER_PROCESS_NAMES = ("gatefinder.exe",)
_LAST_LAUNCHED_PROC = None


def _is_gatefinder_exe_process_name(exe_lower: str, target_basename: str = "") -> bool:
    if not exe_lower:
        return False
    if exe_lower in GATEFINDER_PROCESS_NAMES:
        return True
    if target_basename and exe_lower == target_basename:
        return True
    if exe_lower.startswith("gatefinder") and exe_lower.endswith(".exe"):
        for excluded_tok in ("setup", "unins", "uninstall", "installer", "patch"):
            if excluded_tok in exe_lower:
                return False
        return True
    return False


def is_gatefinder_running(exe_path: str = "") -> bool:
    """
    Rapid (~1-2ms) live GateFinder running check via:
      1. Spawned child process handle (`_LAST_LAUNCHED_PROC.poll()`) if launched in this session.
      2. Win32 Toolhelp32 process snapshot for `GateFinder*.exe` (zero console window).
    """
    global _LAST_LAUNCHED_PROC
    if _LAST_LAUNCHED_PROC is not None:
        try:
            if _LAST_LAUNCHED_PROC.poll() is None:
                return True
        except Exception:
            pass
        _LAST_LAUNCHED_PROC = None

    target_base = os.path.basename(str(exe_path or "").strip().strip('"')).lower() if exe_path else ""

    if sys.platform == "win32":
        try:
            TH32CS_SNAPPROCESS = 0x00000002

            class PROCESSENTRY32(ctypes.Structure):
                _fields_ = [
                    ("dwSize", ctypes.wintypes.DWORD),
                    ("cntUsage", ctypes.wintypes.DWORD),
                    ("th32ProcessID", ctypes.wintypes.DWORD),
                    ("th32DefaultHeapID", ctypes.c_void_p),
                    ("th32ModuleID", ctypes.wintypes.DWORD),
                    ("cntThreads", ctypes.wintypes.DWORD),
                    ("th32ParentProcessID", ctypes.wintypes.DWORD),
                    ("pcPriClassBase", ctypes.c_long),
                    ("dwFlags", ctypes.wintypes.DWORD),
                    ("szExeFile", ctypes.c_char * 260),
                ]

            h_snap = ctypes.windll.kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
            if h_snap and h_snap != -1:
                try:
                    pe = PROCESSENTRY32()
                    pe.dwSize = ctypes.sizeof(PROCESSENTRY32)
                    if ctypes.windll.kernel32.Process32First(h_snap, ctypes.byref(pe)):
                        while True:
                            exe_lower = pe.szExeFile.decode("utf-8", errors="ignore").strip().lower()
                            if _is_gatefinder_exe_process_name(exe_lower, target_base):
                                return True
                            if not ctypes.windll.kernel32.Process32Next(h_snap, ctypes.byref(pe)):
                                break
                finally:
                    ctypes.windll.kernel32.CloseHandle(h_snap)
        except Exception:
            pass

    return False


def is_valid_gatefinder_exe(exe_path: str) -> bool:
    """
    Validates that `exe_path` points to an existing local GateFinder executable
    (and NOT an installer/uninstaller executable).
    """
    if not exe_path or not isinstance(exe_path, str):
        return False
    cleaned = exe_path.strip().strip('"')
    if not cleaned or not os.path.isfile(cleaned):
        return False
    base = os.path.basename(cleaned).lower()
    if not base.endswith(".exe"):
        return False
    if "gatefinder" not in base:
        return False
    for excluded_tok in ("setup", "unins", "uninstall", "installer", "patch"):
        if excluded_tok in base:
            return False
    return True


def _detect_from_msfs_exe_xml(custom_dirs=None) -> str:
    """
    Read-only inspection of MSFS 2020 / 2024 exe.xml <Launch.Addon> entries
    in case GateFinder registered its custom path there.
    """
    try:
        cfg_dirs = msfs_lifecycle.get_msfs_config_dirs(custom_dirs=custom_dirs)
    except Exception:
        cfg_dirs = []

    for cfg_dir in cfg_dirs:
        xml_path = os.path.join(cfg_dir, "exe.xml")
        if not os.path.isfile(xml_path):
            continue
        try:
            with open(xml_path, "rb") as f:
                raw_bytes = f.read()
            if not raw_bytes.strip():
                continue
            root, _ = msfs_lifecycle._parse_simbase_xml(raw_bytes)
            for node in root.findall("Launch.Addon"):
                name_el = node.find("Name")
                path_el = node.find("Path")
                name_txt = (name_el.text or "").strip().lower() if name_el is not None else ""
                path_txt = (path_el.text or "").strip().strip('"') if path_el is not None else ""
                if ("gatefinder" in name_txt or "gatefinder" in path_txt.lower()) and is_valid_gatefinder_exe(path_txt):
                    return os.path.abspath(path_txt)
        except Exception:
            continue
    return ""


def _scan_versioned_gatefinder_subfolders(parent_dir: str) -> str:
    """
    Scans 1 level deep inside `parent_dir` for folders starting with 'GateFinder'
    (sorted descending so newer versions like GateFinder_V2.0.8 take priority).
    """
    if not parent_dir or not os.path.isdir(parent_dir):
        return ""
    try:
        matching_dirs = []
        with os.scandir(parent_dir) as it:
            for entry in it:
                try:
                    if entry.is_dir() and entry.name.lower().startswith("gatefinder"):
                        matching_dirs.append(entry.path)
                except OSError:
                    continue
        matching_dirs.sort(key=lambda p: os.path.basename(p).lower(), reverse=True)
        for folder in matching_dirs:
            direct_exe = os.path.join(folder, "GateFinder.exe")
            if is_valid_gatefinder_exe(direct_exe):
                return os.path.abspath(direct_exe)
            dist_exe = os.path.join(folder, "dist", "GateFinder.exe")
            if is_valid_gatefinder_exe(dist_exe):
                return os.path.abspath(dist_exe)
    except Exception:
        pass
    return ""


def _detect_from_common_locations(custom_env: dict | None = None, extra_roots: list[str] | None = None) -> str:
    """
    Searches common user locations for GateFinder.exe:
      - Desktop (standard & OneDrive Desktop)
      - AppData\\Local & AppData\\Local\\Programs
      - Program Files & Program Files (x86)
      - Sibling folder of Scenery X
      - Drives C: / D: / E: / F: GateFinder folders (including versioned GateFinder_V* subfolders)
    """
    env = custom_env if custom_env is not None else os.environ
    user_profile = env.get("USERPROFILE", "")
    onedrive = env.get("OneDrive", "") or env.get("ONEDRIVE", "")
    local_appdata = env.get("LOCALAPPDATA", "")
    appdata = env.get("APPDATA", "")
    prog_files = env.get("ProgramFiles", r"C:\Program Files")
    prog_files_x86 = env.get("ProgramFiles(x86)", r"C:\Program Files (x86)")

    direct_candidates: list[str] = []
    versioned_search_roots: list[str] = []

    if extra_roots:
        for root in extra_roots:
            if root:
                direct_candidates.append(os.path.join(root, "GateFinder.exe"))
                direct_candidates.append(os.path.join(root, "GateFinder", "GateFinder.exe"))
                versioned_search_roots.append(root)

    # Desktop folders
    desktop_dirs = []
    if user_profile:
        desktop_dirs.append(os.path.join(user_profile, "Desktop"))
    if onedrive:
        desktop_dirs.append(os.path.join(onedrive, "Desktop"))
    for d_dir in desktop_dirs:
        direct_candidates.append(os.path.join(d_dir, "GateFinder.exe"))
        direct_candidates.append(os.path.join(d_dir, "GateFinder", "GateFinder.exe"))
        versioned_search_roots.append(d_dir)

    # AppData\Local & AppData\Roaming
    if local_appdata:
        direct_candidates.append(os.path.join(local_appdata, "GateFinder", "GateFinder.exe"))
        direct_candidates.append(os.path.join(local_appdata, "Programs", "GateFinder", "GateFinder.exe"))
        versioned_search_roots.append(local_appdata)
        versioned_search_roots.append(os.path.join(local_appdata, "Programs"))
    if appdata:
        direct_candidates.append(os.path.join(appdata, "GateFinder", "GateFinder.exe"))

    # Program Files
    for pf in (prog_files, prog_files_x86):
        if pf:
            direct_candidates.append(os.path.join(pf, "GateFinder", "GateFinder.exe"))
            versioned_search_roots.append(pf)

    # Sibling folder next to Scenery X installation / workspace (only when running against real host env)
    if custom_env is None:
        try:
            app_root = os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False) else __file__))
            parent_dir = os.path.dirname(app_root)
            if parent_dir:
                direct_candidates.append(os.path.join(parent_dir, "GateFinder", "GateFinder.exe"))
                direct_candidates.append(os.path.join(parent_dir, "GateFinder", "dist", "GateFinder.exe"))
                versioned_search_roots.append(parent_dir)
        except Exception:
            pass

        # Common drives C:, D:, E:, F:
        for drv in ("C:\\", "D:\\", "E:\\", "F:\\"):
            if not os.path.isdir(drv):
                continue
            gf_root = os.path.join(drv, "GateFinder")
            direct_candidates.append(os.path.join(gf_root, "GateFinder.exe"))
            direct_candidates.append(os.path.join(gf_root, "dist", "GateFinder.exe"))
            for sub in ("Games", "FlightSim", "MSFS Tools", "Tools", "Apps"):
                direct_candidates.append(os.path.join(drv, sub, "GateFinder", "GateFinder.exe"))
            versioned_search_roots.append(gf_root)
            versioned_search_roots.append(drv)

    seen_files = set()
    for cand in direct_candidates:
        if not cand:
            continue
        norm = os.path.normcase(os.path.abspath(cand))
        if norm in seen_files:
            continue
        seen_files.add(norm)
        if is_valid_gatefinder_exe(cand):
            return os.path.abspath(cand)

    seen_roots = set()
    for root_dir in versioned_search_roots:
        if not root_dir:
            continue
        norm_r = os.path.normcase(os.path.abspath(root_dir))
        if norm_r in seen_roots:
            continue
        seen_roots.add(norm_r)
        found_ver = _scan_versioned_gatefinder_subfolders(root_dir)
        if found_ver:
            return found_ver

    return ""


def _detect_from_windows_registry() -> str:
    """Read-only Windows Uninstall registry lookup for GateFinder."""
    if winreg is None or sys.platform != "win32":
        return ""
    uninstall_subkey = r"Software\Microsoft\Windows\CurrentVersion\Uninstall"
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, uninstall_subkey) as root_key:
                count = winreg.QueryInfoKey(root_key)[0]
                for idx in range(count):
                    try:
                        sub_name = winreg.EnumKey(root_key, idx)
                        with winreg.OpenKey(root_key, sub_name) as app_key:
                            disp_name, _ = winreg.QueryValueEx(app_key, "DisplayName")
                            if "gatefinder" not in str(disp_name or "").lower():
                                continue
                            for val_name in ("InstallLocation", "DisplayIcon"):
                                try:
                                    raw_val, _ = winreg.QueryValueEx(app_key, val_name)
                                    cleaned = str(raw_val or "").split(",")[0].strip().strip('"')
                                    if is_valid_gatefinder_exe(cleaned):
                                        return os.path.abspath(cleaned)
                                    if os.path.isdir(cleaned):
                                        cand = os.path.join(cleaned, "GateFinder.exe")
                                        if is_valid_gatefinder_exe(cand):
                                            return os.path.abspath(cand)
                                except OSError:
                                    continue
                    except OSError:
                        continue
        except OSError:
            continue
    return ""


def detect_gatefinder_exe(
    custom_path: str = "",
    custom_env: dict | None = None,
    custom_msfs_dirs: list[str] | None = None,
    extra_roots: list[str] | None = None,
    allow_registry: bool = True,
) -> dict:
    """
    Resolves `GateFinder.exe` using:
      1. User's persisted manual path (`custom_path`) if valid.
      2. MSFS `exe.xml` <Launch.Addon> read-only discovery.
      3. Common user folders & C:/D:/E: GateFinder directories.
      4. Windows Uninstall registry fallback.
    """
    clean_custom = str(custom_path or "").strip().strip('"')
    manual_missing = False

    if clean_custom:
        if is_valid_gatefinder_exe(clean_custom):
            return {
                "detected": True,
                "exe_path": os.path.abspath(clean_custom),
                "source": "manual",
                "manual_path_missing": False,
            }
        manual_missing = True

    if custom_env is None or custom_msfs_dirs is not None:
        xml_hit = _detect_from_msfs_exe_xml(custom_dirs=custom_msfs_dirs)
        if xml_hit:
            return {
                "detected": True,
                "exe_path": xml_hit,
                "source": "msfs_exe_xml",
                "manual_path_missing": manual_missing,
            }

    common_hit = _detect_from_common_locations(custom_env=custom_env, extra_roots=extra_roots)
    if common_hit:
        return {
            "detected": True,
            "exe_path": common_hit,
            "source": "auto",
            "manual_path_missing": manual_missing,
        }

    if allow_registry and custom_env is None:
        reg_hit = _detect_from_windows_registry()
        if reg_hit:
            return {
                "detected": True,
                "exe_path": reg_hit,
                "source": "registry",
                "manual_path_missing": manual_missing,
            }

    return {
        "detected": False,
        "exe_path": "",
        "source": "none",
        "manual_path_missing": manual_missing,
    }


def get_gatefinder_state(settings: dict | None = None, is_running_fn=None) -> dict:
    """Builds the complete GateFinder bridge status payload for the Scenery X UI."""
    st = settings if isinstance(settings, dict) else {}
    custom_path = str(st.get("gatefinder_exe_path") or "").strip()
    auto_launch = bool(st.get("auto_launch_gatefinder_with_msfs", False))

    det = detect_gatefinder_exe(custom_path=custom_path)
    running = bool(is_running_fn()) if callable(is_running_fn) else is_gatefinder_running(det.get("exe_path") or custom_path)

    return {
        "status": "ok",
        "detected": det["detected"],
        "exe_path": det["exe_path"],
        "custom_path": custom_path,
        "source": det["source"],
        "manual_path_missing": det["manual_path_missing"],
        "is_running": running,
        "auto_launch_with_msfs": auto_launch,
    }


def launch_gatefinder(
    custom_path: str = "",
    is_running_fn=None,
    dry_run: bool = False,
    custom_env: dict | None = None,
    custom_msfs_dirs: list[str] | None = None,
    extra_roots: list[str] | None = None,
) -> dict:
    """
    Launches `GateFinder.exe` cleanly from its own working directory ONLY if it is not
    already running in Windows processes. Never spawns duplicate instances.
    """
    global _LAST_LAUNCHED_PROC
    det = detect_gatefinder_exe(
        custom_path=custom_path,
        custom_env=custom_env,
        custom_msfs_dirs=custom_msfs_dirs,
        extra_roots=extra_roots,
        allow_registry=(custom_env is None),
    )
    running_now = bool(is_running_fn()) if callable(is_running_fn) else is_gatefinder_running(det.get("exe_path") or custom_path)

    if running_now:
        return {
            "status": "already_running",
            "detected": det["detected"],
            "exe_path": det["exe_path"],
            "is_running": True,
            "launched": False,
            "message": "GateFinder is already running.",
        }

    if not det["detected"] or not det["exe_path"]:
        return {
            "status": "not_found",
            "detected": False,
            "exe_path": "",
            "is_running": False,
            "launched": False,
            "message": "GateFinder.exe was not detected.",
        }

    exe_path = det["exe_path"]
    work_dir = os.path.dirname(exe_path) or None

    if not dry_run:
        creation_flags = getattr(subprocess, "DETACHED_PROCESS", 0x00000008) if sys.platform == "win32" else 0
        _LAST_LAUNCHED_PROC = subprocess.Popen(
            [exe_path],
            cwd=work_dir,
            creationflags=creation_flags,
            close_fds=True,
        )

    return {
        "status": "ok",
        "detected": True,
        "exe_path": exe_path,
        "source": det["source"],
        "is_running": True,
        "launched": not dry_run,
        "message": "GateFinder launched.",
    }
