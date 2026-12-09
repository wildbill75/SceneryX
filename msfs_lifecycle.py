import os
import re
import sys
import time
import shutil
import subprocess
import threading
import xml.etree.ElementTree as ET


SCENERYX_ADDON_NAME = "SceneryX"
SCENERYX_AUTOSTART_ARG = "--msfs-autostart"


def get_msfs_config_dirs(custom_dirs=None) -> list[str]:
    """
    Discovers all active installed MSFS 2024 and MSFS 2020 configuration directories
    (Microsoft Store / Xbox App and Steam) that contain UserCfg.opt or exe.xml.
    """
    if custom_dirs is not None:
        return [d for d in custom_dirs if d and os.path.isdir(d)]

    local_appdata = os.environ.get("LOCALAPPDATA", "")
    appdata = os.environ.get("APPDATA", "")

    candidates = []
    if local_appdata:
        # MSFS 2024 Store / Xbox
        candidates.append(os.path.join(local_appdata, "Packages", "Microsoft.Limitless_8wekyb3d8bbwe", "LocalCache"))
        # MSFS 2020 Store / Xbox
        candidates.append(os.path.join(local_appdata, "Packages", "Microsoft.FlightSimulator_8wekyb3d8bbwe", "LocalCache"))
    if appdata:
        # MSFS 2024 Steam
        candidates.append(os.path.join(appdata, "Microsoft Flight Simulator 2024"))
        # MSFS 2020 Steam
        candidates.append(os.path.join(appdata, "Microsoft Flight Simulator"))

    detected = []
    seen = set()
    for folder in candidates:
        norm = os.path.normcase(os.path.abspath(folder))
        if norm in seen or not os.path.isdir(folder):
            continue
        has_user_cfg = os.path.isfile(os.path.join(folder, "UserCfg.opt"))
        has_exe_xml = os.path.isfile(os.path.join(folder, "exe.xml"))
        if has_user_cfg or has_exe_xml:
            seen.add(norm)
            detected.append(folder)
    return detected


def resolve_sceneryx_executable_path(explicit_exe_path: str | None = None) -> tuple[str, str]:
    """
    Resolves (executable_path, command_line_args) to register inside MSFS exe.xml.
    """
    if explicit_exe_path:
        return os.path.abspath(explicit_exe_path), SCENERYX_AUTOSTART_ARG

    if getattr(sys, "frozen", False):
        return os.path.abspath(sys.executable), SCENERYX_AUTOSTART_ARG

    # Development fallback: prefer installed SceneryX.exe if present, else pythonw/python + main.py
    local_appdata = os.environ.get("LOCALAPPDATA", "")
    prog_files = os.environ.get("ProgramFiles", r"C:\Program Files")
    installed_candidates = [
        os.path.join(local_appdata, "Programs", "SceneryX", "SceneryX.exe") if local_appdata else "",
        os.path.join(prog_files, "SceneryX", "SceneryX.exe") if prog_files else "",
    ]
    for cand in installed_candidates:
        if cand and os.path.isfile(cand):
            return os.path.abspath(cand), SCENERYX_AUTOSTART_ARG

    main_py = os.path.join(os.path.dirname(os.path.abspath(__file__)), "main.py")
    py_exe = sys.executable
    pyw = os.path.join(os.path.dirname(py_exe), "pythonw.exe")
    if os.path.isfile(pyw):
        py_exe = pyw
    return os.path.abspath(py_exe), f'"{main_py}" {SCENERYX_AUTOSTART_ARG}'


def _decode_exe_xml_bytes(raw_bytes: bytes) -> tuple[str, str]:
    """
    Decodes raw exe.xml bytes safely (supporting UTF-8 BOM, UTF-8, and Windows-1252 / Latin-1)
    and returns (decoded_text, detected_encoding).
    """
    if raw_bytes.startswith(b"\xef\xbb\xbf"):
        return raw_bytes.decode("utf-8-sig"), "utf-8"
    try:
        text = raw_bytes.decode("utf-8")
        m = re.search(r'<\?xml[^>]*encoding=["\']([^"\']+)["\']', text[:200], re.IGNORECASE)
        enc = m.group(1) if m else "utf-8"
        return text, enc
    except UnicodeDecodeError:
        return raw_bytes.decode("cp1252", errors="replace"), "Windows-1252"


def _parse_simbase_xml(raw_bytes: bytes) -> tuple[ET.Element, str]:
    """
    Safely parses an existing MSFS exe.xml document regardless of Windows-1252 or UTF-8 header.
    Raises ET.ParseError if malformed so caller NEVER clobbers a corrupted user file.
    """
    text, orig_encoding = _decode_exe_xml_bytes(raw_bytes)
    clean_text = text.lstrip("\ufeff \t\r\n")
    # Strip encoding attribute from XML declaration before passing str to ElementTree (Expat)
    clean_for_et = re.sub(
        r'(<\?xml[^>]*?)\s+encoding=["\'][^"\']+["\']([^>]*\?>)',
        r"\1\2",
        clean_text,
        count=1,
        flags=re.IGNORECASE,
    )
    root = ET.fromstring(clean_for_et)
    return root, orig_encoding


def _is_sceneryx_addon_node(node: ET.Element) -> bool:
    if node.tag != "Launch.Addon":
        return False
    name_el = node.find("Name")
    path_el = node.find("Path")
    name_txt = (name_el.text or "").strip().lower() if name_el is not None else ""
    path_txt = (path_el.text or "").strip().lower() if path_el is not None else ""
    if name_txt in ("sceneryx", "scenery x"):
        return True
    if path_txt.endswith("\\sceneryx.exe") or path_txt.endswith("/sceneryx.exe"):
        return True
    return False


def _set_or_create_child(parent: ET.Element, tag: str, value: str) -> ET.Element:
    el = parent.find(tag)
    if el is None:
        el = ET.SubElement(parent, tag)
    el.text = value
    return el


def _indent_xml(elem: ET.Element, level: int = 0) -> None:
    i = "\n" + level * "  "
    if len(elem):
        if not elem.text or not elem.text.strip():
            elem.text = i + "  "
        if not elem.tail or not elem.tail.strip():
            elem.tail = i
        last_child = None
        for child in elem:
            _indent_xml(child, level + 1)
            last_child = child
        if last_child is not None and (not last_child.tail or not last_child.tail.strip()):
            last_child.tail = i
    else:
        if level and (not elem.tail or not elem.tail.strip()):
            elem.tail = i


def _write_exe_xml_atomic(exe_xml_path: str, root: ET.Element, encoding_hint: str = "utf-8") -> None:
    _indent_xml(root)
    xml_body = ET.tostring(root, encoding="unicode")
    out_enc = "Windows-1252" if str(encoding_hint).lower() in ("windows-1252", "cp1252") else "utf-8"
    py_codec = "cp1252" if out_enc == "Windows-1252" else "utf-8"

    # Fall back to UTF-8 if any path contains characters outside Windows-1252
    header = f'<?xml version="1.0" encoding="{out_enc}"?>\n'
    full_str = header + xml_body + "\n"
    try:
        encoded = full_str.encode(py_codec)
    except UnicodeEncodeError:
        full_str = '<?xml version="1.0" encoding="utf-8"?>\n' + xml_body + "\n"
        encoded = full_str.encode("utf-8")

    # Preserve one-time initial backup of pre-existing exe.xml before SceneryX's first touch
    bak_path = exe_xml_path + ".sceneryx.bak"
    if os.path.isfile(exe_xml_path) and not os.path.isfile(bak_path):
        try:
            shutil.copy2(exe_xml_path, bak_path)
        except Exception:
            pass

    tmp_path = exe_xml_path + ".sceneryx.tmp"
    with open(tmp_path, "wb") as f:
        f.write(encoded)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp_path, exe_xml_path)


def sync_single_exe_xml(
    exe_xml_path: str,
    enable: bool,
    exe_path: str,
    cmd_args: str = SCENERYX_AUTOSTART_ARG,
) -> dict:
    """
    Non-destructively updates a single MSFS exe.xml file:
      - enable=True: creates valid SimBase.Document exe.xml if missing, or inserts/updates ONLY
        SceneryX's <Launch.Addon> while preserving Fenix, GSX/Couatl, FSUIPC, and all other entries.
      - enable=False: removes ONLY SceneryX's <Launch.Addon> entry while preserving all other entries.
    """
    exists = os.path.isfile(exe_xml_path)
    if not exists and not enable:
        return {"path": exe_xml_path, "status": "noop", "action": "absent"}

    orig_encoding = "utf-8"
    if exists:
        with open(exe_xml_path, "rb") as f:
            raw_bytes = f.read()
        if raw_bytes.strip():
            try:
                root, orig_encoding = _parse_simbase_xml(raw_bytes)
            except Exception as parse_err:
                return {
                    "path": exe_xml_path,
                    "status": "skipped_malformed",
                    "message": f"Existing exe.xml has invalid XML syntax; left untouched for safety: {parse_err}",
                }
        else:
            root = None
    else:
        root = None

    if root is None:
        if not enable:
            return {"path": exe_xml_path, "status": "noop", "action": "empty"}
        root = ET.Element("SimBase.Document", {"Type": "SimConnect", "version": "1,0"})
        _set_or_create_child(root, "Descr", "Launch")
        _set_or_create_child(root, "Filename", "exe.xml")
        _set_or_create_child(root, "Disabled", "False")
        _set_or_create_child(root, "Launch.ManualLoad", "False")

    matching_nodes = [child for child in list(root) if _is_sceneryx_addon_node(child)]

    if enable:
        if matching_nodes:
            addon_el = matching_nodes[0]
            for extra in matching_nodes[1:]:
                root.remove(extra)
        else:
            addon_el = ET.SubElement(root, "Launch.Addon")

        _set_or_create_child(addon_el, "Name", SCENERYX_ADDON_NAME)
        _set_or_create_child(addon_el, "Disabled", "False")
        _set_or_create_child(addon_el, "ManualLoad", "False")
        _set_or_create_child(addon_el, "Path", exe_path)
        if cmd_args:
            _set_or_create_child(addon_el, "CommandLine", cmd_args)
        _set_or_create_child(addon_el, "NewConsole", "False")

        _write_exe_xml_atomic(exe_xml_path, root, orig_encoding)
        return {"path": exe_xml_path, "status": "ok", "action": "registered"}
    else:
        if not matching_nodes:
            return {"path": exe_xml_path, "status": "noop", "action": "not_present"}
        for node in matching_nodes:
            root.remove(node)
        _write_exe_xml_atomic(exe_xml_path, root, orig_encoding)
        return {"path": exe_xml_path, "status": "ok", "action": "removed"}


def sync_msfs_exe_xml(enable: bool, explicit_exe_path: str | None = None, custom_dirs=None) -> dict:
    """
    Synchronizes SceneryX auto-launch registration across all detected MSFS 2024 & MSFS 2020
    configuration directories.
    """
    dirs = get_msfs_config_dirs(custom_dirs=custom_dirs)
    exe_path, cmd_args = resolve_sceneryx_executable_path(explicit_exe_path)
    results = []
    errors = []

    for d in dirs:
        target_xml = os.path.join(d, "exe.xml")
        try:
            res = sync_single_exe_xml(target_xml, enable=bool(enable), exe_path=exe_path, cmd_args=cmd_args)
            results.append(res)
            if res.get("status") == "skipped_malformed":
                errors.append(res.get("message", "Malformed exe.xml"))
        except Exception as exc:
            err_msg = f"{target_xml}: {exc}"
            errors.append(err_msg)
            results.append({"path": target_xml, "status": "error", "message": str(exc)})

    return {
        "status": "ok" if not errors else "partial",
        "enabled": bool(enable),
        "exe_path": exe_path,
        "detected_sim_dirs": dirs,
        "results": results,
        "errors": errors,
    }


class SimulatorLifecycleMonitor:
    """
    Monitors FlightSimulator2024.exe / FlightSimulator.exe lifecycle transitions.
    CRITICAL SAFETY INVARIANT:
      Auto-close ONLY triggers when MSFS transitions from RUNNING -> STOPPED during the
      current Scenery X session while `close_with_msfs` is enabled.
      NEVER closes Scenery X on launch if Scenery X was opened before MSFS!
    """

    def __init__(
        self,
        is_sim_running_fn,
        get_close_setting_fn,
        on_graceful_exit_fn,
        poll_interval_sec: float = 3.0,
        on_sim_stopped_fn=None,
        stop_settle_delay_sec: float = 2.5,
    ):
        self._is_sim_running_fn = is_sim_running_fn
        self._get_close_setting_fn = get_close_setting_fn
        self._on_graceful_exit_fn = on_graceful_exit_fn
        self._on_sim_stopped_fn = on_sim_stopped_fn
        self._poll_interval_sec = max(1.0, float(poll_interval_sec))
        self._stop_settle_delay_sec = max(0.0, float(stop_settle_delay_sec))
        self.was_sim_running_this_session = False
        self._stopped_confirm_ticks = 0
        self._exit_triggered = False
        self._stop_event = threading.Event()
        self._thread = None

    def step_once(self) -> bool:
        """
        Executes a single state-machine evaluation step.
        Returns True iff graceful auto-shutdown was triggered on this step.
        """
        if self._exit_triggered:
            return False

        try:
            sim_running = bool(self._is_sim_running_fn())
        except Exception:
            sim_running = False

        try:
            close_enabled = bool(self._get_close_setting_fn())
        except Exception:
            close_enabled = False

        if sim_running:
            if not self.was_sim_running_this_session:
                print("[Lifecycle] MSFS detected RUNNING — session exit watcher armed.")
            self.was_sim_running_this_session = True
            self._stopped_confirm_ticks = 0
            return False

        # Simulator is currently NOT running
        if not self.was_sim_running_this_session:
            # Scenery X was launched before MSFS: NEVER auto-close!
            self._stopped_confirm_ticks = 0
            return False

        # MSFS was running in this session and has now stopped:
        # Require 2 consecutive stopped polls (~6s) to avoid false triggers.
        self._stopped_confirm_ticks += 1
        if self._stopped_confirm_ticks < 2:
            return False

        # Wait brief file-lock settle grace delay after MSFS process exit before touching scenery files
        if self._stop_settle_delay_sec > 0.0:
            if self._stop_event.wait(self._stop_settle_delay_sec):
                return False
            try:
                if bool(self._is_sim_running_fn()):
                    self._stopped_confirm_ticks = 0
                    return False
            except Exception:
                pass

        # Always notify sim-stopped cleanup hook (e.g. pending_auto_restore) even when close_with_msfs is OFF
        if callable(self._on_sim_stopped_fn):
            try:
                self._on_sim_stopped_fn()
            except Exception as exc:
                print(f"[Lifecycle] Sim-stopped cleanup hook error: {exc}")

        if not close_enabled:
            # MSFS exited while auto-close was OFF: disarm this past run so enabling the setting
            # later in Settings won't unexpectedly close Scenery X while MSFS is already closed.
            self.was_sim_running_this_session = False
            self._stopped_confirm_ticks = 0
            return False

        self._exit_triggered = True
        print("[Lifecycle] MSFS transitioned RUNNING -> STOPPED. Triggering graceful SceneryX exit...")
        try:
            self._on_graceful_exit_fn()
        except Exception as exc:
            print(f"[Lifecycle] Graceful exit handler error: {exc}")
        return True

    def start(self):
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_loop, name="SceneryX-SimLifecycle", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop_event.set()

    def _run_loop(self):
        while not self._stop_event.wait(self._poll_interval_sec):
            if self.step_once():
                break


# ==============================================================================
# SAFE 1-CLICK MSFS FAST-LAUNCH (NO .FLT TARMAC SPAWN — WASM SAFE)
# ==============================================================================
def _parse_installed_packages_path(user_cfg_path: str) -> str:
    """Extracts InstalledPackagesPath from UserCfg.opt if present."""
    if not user_cfg_path or not os.path.isfile(user_cfg_path):
        return ""
    try:
        with open(user_cfg_path, "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                s = line.strip()
                if s.startswith("InstalledPackagesPath"):
                    m = re.search(r'"([^"]+)"', s)
                    if m:
                        return os.path.normpath(m.group(1))
    except Exception:
        pass
    return ""


def _find_steam_executable() -> str:
    """Finds steam.exe via Windows Registry or standard installation paths."""
    if sys.platform == "win32":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
                val, _ = winreg.QueryValueEx(key, "SteamExe")
                if val and os.path.isfile(os.path.normpath(val)):
                    return os.path.normpath(val)
        except Exception:
            pass
    for cand in (
        r"C:\Program Files (x86)\Steam\steam.exe",
        r"C:\Program Files\Steam\steam.exe",
    ):
        if os.path.isfile(cand):
            return cand
    return ""


def detect_installed_msfs_editions(scan_paths=None, custom_env: dict | None = None, active_sim: str = "") -> list[dict]:
    """
    Detects installed MSFS 2024 and MSFS 2020 editions (MS Store / Xbox & Steam)
    and orders them so the edition matching `active_sim` (or the active Community folder) comes first.
    """
    env = custom_env if isinstance(custom_env, dict) else os.environ
    local_appdata = env.get("LOCALAPPDATA", "")
    appdata = env.get("APPDATA", "")

    specs = []
    if local_appdata:
        specs.append({
            "key": "msfs2024_store",
            "edition": "MSFS 2024",
            "platform": "MS_STORE",
            "label": "MSFS 2024 (MS Store)",
            "config_dir": os.path.join(local_appdata, "Packages", "Microsoft.Limitless_8wekyb3d8bbwe", "LocalCache"),
            "app_id": "Microsoft.Limitless_8wekyb3d8bbwe!App",
            "steam_app_id": "",
        })
    if appdata:
        specs.append({
            "key": "msfs2024_steam",
            "edition": "MSFS 2024",
            "platform": "STEAM",
            "label": "MSFS 2024 (Steam)",
            "config_dir": os.path.join(appdata, "Microsoft Flight Simulator 2024"),
            "app_id": "",
            "steam_app_id": "2537590",
        })
    if local_appdata:
        specs.append({
            "key": "msfs2020_store",
            "edition": "MSFS 2020",
            "platform": "MS_STORE",
            "label": "MSFS 2020 (MS Store)",
            "config_dir": os.path.join(local_appdata, "Packages", "Microsoft.FlightSimulator_8wekyb3d8bbwe", "LocalCache"),
            "app_id": "Microsoft.FlightSimulator_8wekyb3d8bbwe!App",
            "steam_app_id": "",
        })
    if appdata:
        specs.append({
            "key": "msfs2020_steam",
            "edition": "MSFS 2020",
            "platform": "STEAM",
            "label": "MSFS 2020 (Steam)",
            "config_dir": os.path.join(appdata, "Microsoft Flight Simulator"),
            "app_id": "",
            "steam_app_id": "1250410",
        })

    active_scan_norms = []
    if isinstance(scan_paths, list):
        for sp in scan_paths:
            if isinstance(sp, dict):
                if not sp.get("enabled", True):
                    continue
                p = sp.get("path", "")
            else:
                p = str(sp or "")
            if p:
                active_scan_norms.append(os.path.normcase(os.path.normpath(p)))

    detected = []
    for idx, sp in enumerate(specs):
        cdir = sp["config_dir"]
        if not os.path.isdir(cdir):
            continue
        ucfg = os.path.join(cdir, "UserCfg.opt")
        exml = os.path.join(cdir, "exe.xml")
        if not (os.path.isfile(ucfg) or os.path.isfile(exml)):
            continue

        pkg_root = _parse_installed_packages_path(ucfg)
        comm_dir = os.path.join(pkg_root, "Community") if pkg_root else ""
        comm_norm = os.path.normcase(os.path.normpath(comm_dir)) if comm_dir else ""
        pkg_norm = os.path.normcase(os.path.normpath(pkg_root)) if pkg_root else ""

        matches_scan = False
        for sn in active_scan_norms:
            if (comm_norm and (sn == comm_norm or sn.startswith(comm_norm + os.sep))) or (
                pkg_norm and (sn == pkg_norm or sn.startswith(pkg_norm + os.sep))
            ):
                matches_scan = True
                break
            if sp["edition"] == "MSFS 2024" and ("2024" in sn or "limitless" in sn):
                matches_scan = True
                break
            if sp["edition"] == "MSFS 2020" and ("microsoft.flightsimulator_8wekyb3d8bbwe" in sn or "onestore" in sn):
                matches_scan = True
                break

        act_sim_clean = str(active_sim or "").strip()
        matches_active_sim = (
            (act_sim_clean == "2024" and sp["edition"] == "MSFS 2024")
            or (act_sim_clean == "2020" and sp["edition"] == "MSFS 2020")
        )
        entry = {
            **sp,
            "installed_packages_path": pkg_root,
            "community_dir": comm_dir,
            "matches_active_scan": matches_scan,
            "matches_active_sim": matches_active_sim,
            "_priority": (0 if matches_active_sim else 1, 0 if matches_scan else 1, idx),
        }
        detected.append(entry)

    detected.sort(key=lambda x: x["_priority"])
    for d in detected:
        d.pop("_priority", None)
    return detected


def build_safe_msfs_launch_command(edition_info: dict, steam_exe: str | None = None) -> list[str]:
    """
    Constructs the native `-FastLaunch` command line for MS Store or Steam MSFS.
    CRITICAL WASM SAFETY INVARIANT:
      NEVER appends a `.flt` or `.pln` file argument (which breaks WASM initialization
      on Fenix A320 / iniBuilds A350 in MSFS 2024).
    """
    if not isinstance(edition_info, dict):
        raise ValueError("Invalid simulator edition descriptor.")

    platform = str(edition_info.get("platform") or "").upper()
    if platform == "MS_STORE":
        app_id = str(edition_info.get("app_id") or "").strip()
        if not app_id:
            raise ValueError("Missing MS Store AppUserModelId.")
        cmd = ["cmd.exe", "/c", "start", "", f"shell:AppsFolder\\{app_id}", "-FastLaunch"]
    elif platform == "STEAM":
        steam_app_id = str(edition_info.get("steam_app_id") or "").strip()
        if not steam_app_id:
            raise ValueError("Missing Steam AppID.")
        resolved_steam = steam_exe if steam_exe is not None else _find_steam_executable()
        if resolved_steam and os.path.isfile(resolved_steam):
            cmd = [resolved_steam, "-applaunch", steam_app_id, "-FastLaunch"]
        else:
            cmd = ["cmd.exe", "/c", "start", "", f"steam://rungameid/{steam_app_id}//-FastLaunch"]
    else:
        raise ValueError(f"Unsupported simulator platform: {platform}")

    # Enforce strict zero-.flt safety check
    for arg in cmd:
        low = str(arg).lower()
        if low.endswith(".flt") or ".flt " in low:
            raise RuntimeError("Unsafe .flt argument blocked for MSFS WASM protection.")
    return cmd


def verify_scenery_folders_ready(scan_paths=None) -> dict:
    """Verifies configured Community / addon folders and junctions are accessible on disk before launching MSFS."""
    checked = 0
    accessible = 0
    if isinstance(scan_paths, list):
        for sp in scan_paths:
            if isinstance(sp, dict):
                if not sp.get("enabled", True):
                    continue
                p = sp.get("path", "")
            else:
                p = str(sp or "")
            if not p:
                continue
            checked += 1
            if os.path.isdir(p):
                try:
                    # Touch directory listing to ensure junction/mount is responsive
                    with os.scandir(p) as it:
                        next(it, None)
                    accessible += 1
                except Exception:
                    pass
    return {"checked": checked, "accessible": accessible, "ready": (checked == 0 or accessible > 0)}


def launch_msfs_simulator_fast(
    is_sim_running_fn=None,
    scan_paths=None,
    preferred_key: str = "",
    custom_env: dict | None = None,
    dry_run: bool = False,
    active_sim: str = "",
) -> dict:
    """
    Safely launches the user's detected MSFS 2024 / MSFS 2020 installation with `-FastLaunch`.
    Refuses cleanly if MSFS is already running. Never passes any `.flt` file.
    """
    if callable(is_sim_running_fn):
        try:
            if bool(is_sim_running_fn()):
                return {
                    "status": "already_running",
                    "is_sim_running": True,
                    "message": "Microsoft Flight Simulator is already running.",
                }
        except Exception:
            pass

    readiness = verify_scenery_folders_ready(scan_paths=scan_paths)
    if not readiness["ready"]:
        return {
            "status": "error",
            "message": "Configured MSFS Community scenery folder is currently inaccessible.",
        }

    editions = detect_installed_msfs_editions(scan_paths=scan_paths, custom_env=custom_env, active_sim=active_sim)
    if not editions:
        return {
            "status": "error",
            "message": "Could not detect an installed MSFS 2024 or MSFS 2020 configuration on this PC.",
        }

    target = editions[0]
    if preferred_key:
        for ed in editions:
            if ed.get("key") == preferred_key or ed.get("edition", "").upper() == preferred_key.upper():
                target = ed
                break

    cmd = build_safe_msfs_launch_command(target)

    if not dry_run:
        creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000) if sys.platform == "win32" else 0
        subprocess.Popen(
            cmd,
            creationflags=creation_flags,
            close_fds=True,
        )

    return {
        "status": "ok",
        "launched": not dry_run,
        "key": target["key"],
        "edition": target["edition"],
        "platform": target["platform"],
        "label": target["label"],
        "command": cmd,
        "available_editions": [
            {"key": e["key"], "edition": e["edition"], "platform": e["platform"], "label": e["label"]}
            for e in editions
        ],
    }
