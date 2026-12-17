"""Resume a flight after SceneryX was closed, or after MSFS quit or crashed.

Until now the OUT/OFF times of a leg in progress only lived in memory. Closing SceneryX (or losing
SimConnect) wiped them on purpose, so that a half-tracked leg can never be logged as a real flight.
That was safe but meant a closed app lost the whole leg.

This module keeps a *flight checkpoint* next to the rotation files:

* While a leg is in progress (OUT reached, IN not yet) the full rotation state is written to
  ``%APPDATA%\\SceneryX\\active_flight_checkpoint.json`` about every 10 seconds, and immediately at each
  OUT / OFF / ON. Two generations are kept and each file carries a checksum, so a half-written or
  corrupt file is never trusted.
* When SimConnect shows the same aircraft close to the last known position, the leg is picked up again:
  automatically when it is clearly the same MSFS process (case 1: only SceneryX was restarted), or as a
  proposal when MSFS itself was restarted (case 2).
* logbook.db is never touched here. A leg only reaches the logbook through the normal IN path, so the
  anti-fake-flight checks stay in charge. A resumed leg is flagged ``resumed``; if the landing happened
  while nobody was watching it is also flagged ``landing_unobserved`` and kept out of the online ranking.

The matching rules (:func:`evaluate_candidate`) are pure functions. The runtime part works on
``flight_remote_server._DISPATCH_ROTATION_STATE`` and is imported lazily to avoid a circular import.
"""
import copy
import hashlib
import json
import math
import os
import threading
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, Optional, Tuple

import sx_log

SCHEMA_VERSION = 1
WRITE_INTERVAL_SEC = 10.0
MAX_AGE_SEC = 7 * 24 * 3600.0
STABLE_TICKS_BEFORE_MATCH = 3
# Keys added to a leg's OOOI entry when it is picked up again
RESUME_FLAG_KEYS = ("resumed", "resume_count", "resume_gap_sec", "resume_same_process", "landing_unobserved", "foqa_pre_gap")

# Same MSFS process (SceneryX was restarted): the aircraft kept flying while nobody was tracking it.
# At most 4x sim rate and 700 kt ground speed, plus a margin for the telemetry delay.
_MAX_FLOWN_KT = 700.0
_MAX_SIM_RATE = 4.0
_AIRBORNE_RELOAD_TOLERANCE_NM = 40.0   # MSFS restored an autosave: position may be a bit older than our checkpoint
_GROUND_RELOAD_TOLERANCE_NM = 1.5
_GROUND_SAME_PROCESS_TOLERANCE_NM = 5.0


# ---------------------------------------------------------------------------
# Files
# ---------------------------------------------------------------------------

def get_checkpoint_path(path_override: Optional[str] = None) -> str:
    if path_override:
        return str(path_override)
    appdata = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(appdata, "SceneryX", "active_flight_checkpoint.json")


def _prev_path(path: str) -> str:
    return path + ".prev"


def _canonical(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)


def _checksum(body: Dict[str, Any]) -> str:
    return hashlib.sha256(_canonical(body).encode("utf-8")).hexdigest()[:24]


def write_checkpoint(payload: Dict[str, Any], path_override: Optional[str] = None, durable: bool = False) -> bool:
    """Atomically writes the checkpoint and keeps the previous generation as ``.prev``."""
    target = get_checkpoint_path(path_override)
    try:
        os.makedirs(os.path.dirname(target), exist_ok=True)
        body = dict(payload)
        body["schema_version"] = SCHEMA_VERSION
        doc = {"checksum": _checksum(body), "body": body}
        tmp = f"{target}.{os.getpid()}.{int(time.time() * 1000)}.tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, ensure_ascii=False, default=str)
            fh.flush()
            if durable:
                os.fsync(fh.fileno())
        if os.path.exists(target):
            try:
                os.replace(target, _prev_path(target))
            except OSError as err:
                sx_log.swallowed("flight_resume.write_checkpoint.rotate", err)
        os.replace(tmp, target)
        return True
    except Exception as err:
        sx_log.swallowed("flight_resume.write_checkpoint", err)
        return False


def _read_one(path: str) -> Optional[Dict[str, Any]]:
    if not os.path.isfile(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as fh:
            doc = json.load(fh)
    except Exception as err:
        sx_log.swallowed("flight_resume._read_one", err)
        return None
    body = doc.get("body") if isinstance(doc, dict) else None
    if not isinstance(body, dict) or doc.get("checksum") != _checksum(body):
        return None
    if int(body.get("schema_version") or 0) != SCHEMA_VERSION:
        return None
    if not isinstance(body.get("rotation"), dict):
        return None
    return body


def load_checkpoint(path_override: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Returns the newest intact checkpoint (current file, else the previous generation), or None."""
    target = get_checkpoint_path(path_override)
    return _read_one(target) or _read_one(_prev_path(target))


def delete_checkpoint(path_override: Optional[str] = None) -> bool:
    target = get_checkpoint_path(path_override)
    removed = False
    for p in (target, _prev_path(target)):
        try:
            if os.path.exists(p):
                os.remove(p)
                removed = True
        except OSError as err:
            sx_log.swallowed("flight_resume.delete_checkpoint", err)
    return removed


# ---------------------------------------------------------------------------
# Matching (pure)
# ---------------------------------------------------------------------------

def haversine_nm(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r_nm = 3440.065
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r_nm * math.asin(min(1.0, math.sqrt(a)))


def _norm(s: Any) -> str:
    return " ".join(str(s or "").strip().lower().split())


def _is_airborne_phase(oooi: Dict[str, Any]) -> bool:
    return oooi.get("off_min") is not None and oooi.get("on_min") is None


def get_msfs_identity() -> Optional[Tuple[int, int]]:
    """(pid, process start time) of the running MSFS, or None when it cannot be read (not Windows, no access)."""
    try:
        import ctypes
        from ctypes import wintypes
        import flight_perf_tracker
        pid, _name = flight_perf_tracker.find_msfs_pid()
        if not pid:
            return None
        k32 = ctypes.windll.kernel32
        k32.OpenProcess.restype = wintypes.HANDLE
        handle = k32.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return None
        try:
            created, exited, kernel, user = (wintypes.FILETIME() for _ in range(4))
            if not k32.GetProcessTimes(handle, ctypes.byref(created), ctypes.byref(exited), ctypes.byref(kernel), ctypes.byref(user)):
                return None
            start = (created.dwHighDateTime << 32) | created.dwLowDateTime
            return int(pid), int(start)
        finally:
            k32.CloseHandle(handle)
    except Exception as err:
        sx_log.swallowed("flight_resume.get_msfs_identity", err)
        return None


def evaluate_candidate(
    ckpt: Dict[str, Any],
    live: Dict[str, Any],
    msfs_identity: Optional[Tuple[int, int]] = None,
    now_wall: Optional[float] = None,
) -> Dict[str, Any]:
    """Decides whether the aircraft seen by SimConnect is the flight stored in ``ckpt``.

    verdict: ``auto``   same MSFS process, same aircraft, plausible position: pick the leg up silently;
             ``prompt`` same flight as far as we can tell, but MSFS was restarted: ask the pilot;
             ``reject`` not this flight (other aircraft, other place, too old).
    """
    now_wall = time.time() if now_wall is None else float(now_wall)
    last = ckpt.get("last") or {}
    reasons = []
    out = {
        "verdict": "reject", "same_process": False, "dist_nm": None, "reasons": reasons,
        "gap_wall_sec": max(0.0, now_wall - float(ckpt.get("saved_wall") or now_wall)),
        "gap_sim_sec": None, "landing_during_gap": False, "fuel_increased": False,
    }
    if out["gap_wall_sec"] > MAX_AGE_SEC:
        reasons.append("expired")
        return out

    # 1. Same aircraft
    ck_id, lv_id = _norm(last.get("atc_id")), _norm(live.get("atc_id"))
    ck_title, lv_title = _norm(last.get("aircraft")), _norm(live.get("aircraft"))
    if ck_id and lv_id:
        if ck_id != lv_id:
            reasons.append("aircraft_changed")
            return out
    elif ck_title and lv_title and ck_title != lv_title:
        reasons.append("aircraft_changed")
        return out

    # 2. Same MSFS process?
    ck_ident = ckpt.get("msfs") or {}
    gap_wall = out["gap_wall_sec"]
    abs_ck, abs_lv = last.get("abs_sec"), live.get("absolute_time_sec")
    gap_sim = None
    if abs_ck is not None and abs_lv is not None:
        gap_sim = float(abs_lv) - float(abs_ck)
    if msfs_identity is not None and ck_ident.get("pid") is not None and ck_ident.get("start") is not None:
        same_process = (int(ck_ident["pid"]) == int(msfs_identity[0]) and int(ck_ident["start"]) == int(msfs_identity[1]))
    elif gap_wall <= 40.0:
        same_process = True
    elif gap_sim is not None:
        # Identity unreadable: a running sim's clock moved on with the wall clock, a reloaded one did not.
        same_process = 0.6 * gap_wall - 30.0 <= gap_sim <= _MAX_SIM_RATE * gap_wall + 60.0
    else:
        same_process = False
    out["same_process"] = bool(same_process)
    if gap_sim is not None and 0.0 <= gap_sim <= 12 * 3600.0:
        out["gap_sim_sec"] = float(gap_sim)
    elif same_process:
        out["gap_sim_sec"] = float(gap_wall)
    else:
        out["gap_sim_sec"] = 0.0

    # 3. Position
    if None in (last.get("lat"), last.get("lon"), live.get("lat"), live.get("lon")):
        reasons.append("no_position")
        return out
    dist = haversine_nm(float(last["lat"]), float(last["lon"]), float(live["lat"]), float(live["lon"]))
    out["dist_nm"] = round(dist, 2)
    was_airborne = last.get("on_ground") is False
    now_airborne = live.get("on_ground") is False
    if same_process:
        reach = _MAX_FLOWN_KT * _MAX_SIM_RATE * (gap_wall / 3600.0) + 3.0
        if not was_airborne and not now_airborne:
            reach = min(reach, _GROUND_SAME_PROCESS_TOLERANCE_NM)
        allowed = reach
    else:
        allowed = _AIRBORNE_RELOAD_TOLERANCE_NM if (was_airborne or now_airborne) else _GROUND_RELOAD_TOLERANCE_NM
    if dist > allowed:
        reasons.append(f"position_mismatch({dist:.1f}nm>{allowed:.1f}nm)")
        return out

    # 4. Informational
    fuel_ck, fuel_lv = last.get("fuel_kg"), live.get("fuel_total_kg")
    if fuel_ck is not None and fuel_lv is not None and float(fuel_lv) > float(fuel_ck) + max(50.0, 0.03 * float(fuel_ck)):
        out["fuel_increased"] = True
        reasons.append("fuel_increased")
    rot = ckpt.get("rotation") or {}
    oooi = (rot.get("oooi_by_leg") or {}).get(str(ckpt.get("leg_index")), {})
    if _is_airborne_phase(oooi) and live.get("on_ground") is True and float(live.get("ground_speed_kts") or 0.0) < 35.0:
        out["landing_during_gap"] = True
    out["verdict"] = "auto" if same_process else "prompt"
    return out


def summarize(ckpt: Dict[str, Any]) -> Dict[str, Any]:
    """Short description of a checkpoint for the UI."""
    rot = ckpt.get("rotation") or {}
    idx = int(ckpt.get("leg_index") or 0)
    legs = rot.get("legs") or []
    lg = legs[idx] if 0 <= idx < len(legs) else {}
    oooi = (rot.get("oooi_by_leg") or {}).get(str(idx), {})
    return {
        "rotation_id": str(rot.get("rotation_id") or ""),
        "leg_index": idx,
        "total_legs": len(legs),
        "dep_icao": str(lg.get("dep_icao") or ""),
        "arr_icao": str(lg.get("arr_icao") or ""),
        "flight_number": str(lg.get("flight_number") or ""),
        "aircraft": str((ckpt.get("last") or {}).get("aircraft") or rot.get("aircraft_name") or ""),
        "phase": str(ckpt.get("phase") or oooi.get("phase") or ""),
        "out_hhmm": str(oooi.get("out_hhmm") or ""),
        "off_hhmm": str(oooi.get("off_hhmm") or ""),
        "saved_at_utc": str(ckpt.get("saved_at_utc") or ""),
    }


# ---------------------------------------------------------------------------
# Runtime (uses the live rotation state)
# ---------------------------------------------------------------------------

_RT_LOCK = threading.RLock()
_RT: Dict[str, Any] = {
    "seq": 0,
    "last_write_mono": 0.0,
    "last_sig": None,
    "tracked": None,          # (rotation_id, leg_index) whose checkpoint we are keeping up to date
    "eval_key": None,         # what was last compared with the checkpoint
    "stable_pos": None,
    "stable_count": 0,
    "notice": None,           # shown by the UI after a re-attach
    "pending": None,          # proposal waiting for the pilot (MSFS was restarted)
}


def _fr():
    import flight_remote_server
    return flight_remote_server


def _reset_runtime_for_tests() -> None:
    with _RT_LOCK:
        _RT.update({"seq": 0, "last_write_mono": 0.0, "last_sig": None, "tracked": None, "eval_key": None,
                    "stable_pos": None, "stable_count": 0, "notice": None, "pending": None})


def _in_progress_leg(state: Dict[str, Any]) -> Optional[Tuple[int, Dict[str, Any]]]:
    """(leg index, OOOI entry) when a leg is between OUT and IN, else None."""
    fr = _fr()
    legs = state.get("legs") or []
    if not state.get("has_rotation") or not legs:
        return None
    idx = max(0, min(len(legs) - 1, int(state.get("active_flight_leg_index", 0) or 0)))
    oooi = (state.get("oooi_by_leg") or {}).get(str(idx))
    if not isinstance(oooi, dict):
        return None
    if oooi.get("out_min") is None or oooi.get("in_min") is not None or oooi.get("logbook_recorded"):
        return None
    if fr._is_leg_completed_unlocked(state, idx):
        return None
    return idx, oooi


def _live_last(telem: Dict[str, Any]) -> Dict[str, Any]:
    keys = ("lat", "lon", "heading_true_deg", "ground_speed_kts", "agl_ft", "on_ground", "aircraft", "atc_id",
            "zulu_time_sec", "absolute_time_sec", "sim_session_id", "is_paused", "sim_rate", "fuel_total_kg")
    d = {k: telem.get(k) for k in keys}
    d["fuel_kg"] = d.pop("fuel_total_kg")
    d["zulu_sec"] = d.pop("zulu_time_sec")
    d["abs_sec"] = d.pop("absolute_time_sec")
    return d


_IDENTITY_CACHE: Dict[str, Any] = {"ts": 0.0, "value": None}


def _cached_msfs_identity(max_age_sec: float = 60.0) -> Optional[Tuple[int, int]]:
    """get_msfs_identity() walks the process list: do it at most once a minute while checkpoints are written."""
    now = time.monotonic()
    if now - _IDENTITY_CACHE["ts"] >= max_age_sec or _IDENTITY_CACHE["value"] is None:
        _IDENTITY_CACHE["value"] = get_msfs_identity()
        _IDENTITY_CACHE["ts"] = now
    return _IDENTITY_CACHE["value"]


def _build_payload(state: Dict[str, Any], idx: int, oooi: Dict[str, Any], telem: Dict[str, Any]) -> Dict[str, Any]:
    fr = _fr()
    rotation = {k: copy.deepcopy(state[k]) for k in fr._ACTIVE_ROTATION_PERSIST_KEYS if k in state}
    ident = _cached_msfs_identity()
    foqa = fr._capture_live_foqa_snapshot()
    with _RT_LOCK:
        _RT["seq"] += 1
        seq = _RT["seq"]
    return {
        "seq": seq,
        "saved_at_utc": datetime.now(timezone.utc).isoformat(),
        "saved_wall": time.time(),
        "rotation_id": str(state.get("rotation_id") or ""),
        "leg_index": int(idx),
        "phase": str(oooi.get("phase") or ""),
        "msfs": {"pid": ident[0], "start": ident[1]} if ident else {},
        "last": _live_last(telem),
        "rotation": rotation,
        "foqa_snapshot": dict(foqa) if isinstance(foqa, dict) else None,
    }


def write_now(path_override: Optional[str] = None, telem: Optional[Dict[str, Any]] = None, durable: bool = True) -> bool:
    """Writes a checkpoint immediately if a leg is in progress and SimConnect is alive (used when SceneryX closes)."""
    fr = _fr()
    telem = telem if isinstance(telem, dict) else fr._get_live_simconnect_data()
    if not telem.get("connected"):
        return False
    with fr._DISPATCH_ROTATION_LOCK:
        info = _in_progress_leg(fr._DISPATCH_ROTATION_STATE)
        if info is None:
            return False
        payload = _build_payload(fr._DISPATCH_ROTATION_STATE, info[0], info[1], telem)
    ok = write_checkpoint(payload, path_override, durable=durable)
    if ok:
        with _RT_LOCK:
            _RT["last_write_mono"] = time.monotonic()
    return ok


def _finish_tracked_if_needed(state: Dict[str, Any], path_override: Optional[str]) -> None:
    """The tracked leg is no longer in progress: delete the checkpoint if it was completed, keep it if it was interrupted."""
    fr = _fr()
    with _RT_LOCK:
        tracked = _RT["tracked"]
        if not tracked:
            return
        _RT["tracked"] = None
        _RT["last_sig"] = None
    rot_id, idx = tracked
    if str(state.get("rotation_id") or "") == rot_id and fr._is_leg_completed_unlocked(state, idx):
        delete_checkpoint(path_override)


def maintain_checkpoint(telem: Dict[str, Any], path_override: Optional[str] = None, now_mono: Optional[float] = None) -> str:
    """Called from the telemetry poller. Returns what it did: 'written', 'idle', 'skipped'."""
    fr = _fr()
    now_mono = time.monotonic() if now_mono is None else float(now_mono)
    with fr._DISPATCH_ROTATION_LOCK:
        state = fr._DISPATCH_ROTATION_STATE
        info = _in_progress_leg(state)
        if info is None:
            _finish_tracked_if_needed(state, path_override)
            return "idle"
        if not telem.get("connected"):
            return "skipped"  # keep the last good checkpoint; the rotation is about to be rolled back in memory
        idx, oooi = info
        sig = (str(state.get("rotation_id") or ""), idx, oooi.get("out_min") is not None,
               oooi.get("off_min") is not None, oooi.get("on_min") is not None, bool(oooi.get("resumed")))
        with _RT_LOCK:
            due = sig != _RT["last_sig"] or (now_mono - _RT["last_write_mono"]) >= WRITE_INTERVAL_SEC
            event = sig != _RT["last_sig"]
        if not due:
            return "skipped"
        payload = _build_payload(state, idx, oooi, telem)
        with _RT_LOCK:
            _RT["tracked"] = (sig[0], idx)
            _RT["last_sig"] = sig
    ok = write_checkpoint(payload, path_override, durable=event)
    if ok:
        with _RT_LOCK:
            _RT["last_write_mono"] = now_mono
    return "written" if ok else "skipped"


def _snap_baselines(oooi: Dict[str, Any], live: Dict[str, Any]) -> None:
    """Forget every 'previous tick' reading so the gap is neither counted as flying time nor mistaken for a teleport."""
    for k in ("last_tick_ts", "last_zulu_sec", "last_abs_time_sec", "last_lat", "last_lon"):
        oooi[k] = None
    oooi["last_sim_date_str"] = ""
    oooi["pbrake_stop_since_ts"] = None
    oooi["pbrake_stop_sim_sec"] = 0.0
    if oooi.get("off_min") is not None and oooi.get("in_min") is None:
        oooi["off_sim_session_id"] = live.get("sim_session_id")


def apply_resume(
    ckpt: Dict[str, Any],
    live: Dict[str, Any],
    info: Dict[str, Any],
    path_override: Optional[str] = None,
    db_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Puts the checkpointed leg back into the live rotation state."""
    fr = _fr()
    saved = copy.deepcopy(ckpt["rotation"])
    idx = int(ckpt.get("leg_index") or 0)
    with fr._DISPATCH_ROTATION_LOCK:
        # logbook.db is the source of truth: a leg that already reached it is finished, not resumable
        fr._hydrate_completed_legs_from_logbook_unlocked(saved, db_path=db_path)
        legs = saved.get("legs") or []
        if not legs or not (0 <= idx < len(legs)) or fr._is_leg_completed_unlocked(saved, idx):
            delete_checkpoint(path_override)
            return {"status": "stale", "reason": "leg_already_completed"}

        fr._reset_rotation_state_unlocked()
        state = fr._DISPATCH_ROTATION_STATE
        if db_path:
            state["_test_logbook_db_path"] = str(db_path)
        for k in fr._ACTIVE_ROTATION_PERSIST_KEYS:
            if k in saved:
                state[k] = saved[k]
        state["has_rotation"] = True
        state["total_legs"] = len(legs)
        state["active_flight_leg_index"] = idx
        state["focused_leg_index"] = idx
        state["restored_from_disk"] = False
        # a SceneryX pause only still holds if MSFS is still paused
        if not live.get("is_paused"):
            state["on_break"] = False
            state["break_started_ts"] = None
            for k in ("pause_mode", "pause_context"):
                state[k] = ""
            state["paused_at_epoch"] = None
            state["paused_prep_remaining_min"] = None

        oooi_map = state.setdefault("oooi_by_leg", {})
        oooi = fr._ensure_oooi_entry(oooi_map, idx)
        was_airborne = oooi.get("off_min") is not None and oooi.get("on_min") is None
        gap_sim = float(info.get("gap_sim_sec") or 0.0)
        gap_wall = float(info.get("gap_wall_sec") or 0.0)
        _snap_baselines(oooi, live)
        oooi["resumed"] = True
        oooi["resume_count"] = int(oooi.get("resume_count") or 0) + 1
        oooi["resume_gap_sec"] = round(float(oooi.get("resume_gap_sec") or 0.0) + (gap_sim if info.get("same_process") else gap_wall), 1)
        oooi["resume_same_process"] = bool(info.get("same_process"))
        if ckpt.get("foqa_snapshot"):
            oooi["foqa_pre_gap"] = ckpt["foqa_snapshot"]
        if was_airborne and gap_sim > 0.0:
            # the aircraft kept flying (or the sim was saved in flight): the gap was flight time
            oooi["airborne_sec"] = float(oooi.get("airborne_sec") or 0.0) + min(gap_sim, 8 * 3600.0)
        if info.get("landing_during_gap"):
            # It landed while nobody watched: no touchdown rate exists. Logged as such, kept out of the ranking.
            z = live.get("zulu_time_sec")
            on_min = int(float(z) // 60) % 1440 if z is not None else None
            oooi["landing_unobserved"] = True
            oooi["on_min"] = on_min
            oooi["on_hhmm"] = fr._fmt_hhmm(on_min) if on_min is not None else ""
            oooi["on_lat"], oooi["on_lon"] = live.get("lat"), live.get("lon")
            oooi["slowed_on_ground"] = True
            oooi["phase"] = "TAXI_IN"
        fr._sync_foqa_monitor_for_leg(state, idx, reset=True)
        fr._save_active_rotation_to_disk_unlocked(state)
        lg = legs[idx]
        notice = {
            "id": uuid.uuid4().hex[:12],
            "kind": "reattached" if info.get("same_process") else "resumed",
            "rotation_id": str(state.get("rotation_id") or ""),
            "leg_index": idx,
            "dep_icao": str(lg.get("dep_icao") or ""),
            "arr_icao": str(lg.get("arr_icao") or ""),
            "gap_sec": int(oooi["resume_gap_sec"]),
            "landing_unobserved": bool(oooi.get("landing_unobserved")),
            "fuel_increased": bool(info.get("fuel_increased")),
            "ts": time.time(),
        }
    with _RT_LOCK:
        _RT["notice"] = notice
        _RT["pending"] = None
        _RT["tracked"] = (notice["rotation_id"], idx)
        _RT["last_sig"] = None
    print(f"[FlightResume] Leg {idx + 1} picked up again ({notice['dep_icao']}->{notice['arr_icao']}, gap {notice['gap_sec']}s, "
          f"same_process={bool(info.get('same_process'))}, landing_unobserved={notice['landing_unobserved']})")
    return {"status": "resumed", "notice": notice}


def _position_stable(telem: Dict[str, Any]) -> bool:
    """True once SimConnect has reported the same spot for a few ticks (MSFS spawns the aircraft in steps)."""
    lat, lon = telem.get("lat"), telem.get("lon")
    if lat is None or lon is None or (abs(float(lat)) < 1e-6 and abs(float(lon)) < 1e-6):
        _RT["stable_pos"], _RT["stable_count"] = None, 0
        return False
    prev = _RT["stable_pos"]
    if prev is not None and haversine_nm(prev[0], prev[1], float(lat), float(lon)) <= 1.0:
        _RT["stable_count"] += 1
    else:
        _RT["stable_count"] = 1
    _RT["stable_pos"] = (float(lat), float(lon))
    return _RT["stable_count"] >= STABLE_TICKS_BEFORE_MATCH


def check_for_resumable_flight(
    telem: Dict[str, Any],
    path_override: Optional[str] = None,
    db_path: Optional[str] = None,
    msfs_identity: Optional[Tuple[int, int]] = None,
    now_wall: Optional[float] = None,
) -> Optional[Dict[str, Any]]:
    """Called from the telemetry poller. Compares the aircraft SimConnect shows with the stored checkpoint."""
    fr = _fr()
    with _RT_LOCK:
        if not telem.get("connected") or not telem.get("in_flight") or telem.get("agl_ft") is None:
            _RT["stable_pos"], _RT["stable_count"] = None, 0
            _RT["eval_key"] = None
            return None
        if not _position_stable(telem):
            return None
        key = (telem.get("sim_session_id"), _norm(telem.get("aircraft")),
               round(float(telem["lat"]), 1), round(float(telem["lon"]), 1))
        if key == _RT["eval_key"]:
            return None
        _RT["eval_key"] = key

    with fr._DISPATCH_ROTATION_LOCK:
        if _in_progress_leg(fr._DISPATCH_ROTATION_STATE) is not None:
            return None  # SceneryX is already tracking a leg
    ckpt = load_checkpoint(path_override)
    if ckpt is None:
        return None
    ident = msfs_identity if msfs_identity is not None else get_msfs_identity()
    info = evaluate_candidate(ckpt, telem, ident, now_wall=now_wall)
    if info["verdict"] == "auto":
        return apply_resume(ckpt, telem, info, path_override=path_override, db_path=db_path)
    if info["verdict"] == "prompt":
        # Step 2: the pilot confirms before MSFS-restart resumes are applied (not wired to the UI yet).
        with _RT_LOCK:
            _RT["pending"] = {"summary": summarize(ckpt), "match": info, "ts": time.time()}
        return {"status": "pending"}
    return None


def tick(telem: Optional[Dict[str, Any]] = None) -> None:
    """One poller step: keep the checkpoint fresh, then look for a flight to pick up."""
    fr = _fr()
    telem = telem if isinstance(telem, dict) else fr._get_live_simconnect_data()
    maintain_checkpoint(telem)
    check_for_resumable_flight(telem)


def get_status() -> Dict[str, Any]:
    with _RT_LOCK:
        notice = dict(_RT["notice"]) if _RT["notice"] else None
        pending = copy.deepcopy(_RT["pending"]) if _RT["pending"] else None
    return {"notice": notice, "pending": pending}


def dismiss_notice() -> None:
    with _RT_LOCK:
        _RT["notice"] = None


def abandon(path_override: Optional[str] = None) -> Dict[str, Any]:
    """The pilot does not want this leg back: forget it exactly like a crash did before, and write nothing to the logbook."""
    fr = _fr()
    with fr._DISPATCH_ROTATION_LOCK:
        state = fr._DISPATCH_ROTATION_STATE
        if state.get("has_rotation") and state.get("legs"):
            fr._sanitize_unfinished_oooi_after_crash_unlocked(state, reason="user_abandon")
            for oooi in (state.get("oooi_by_leg") or {}).values():
                if isinstance(oooi, dict) and not oooi.get("logbook_recorded"):
                    for k in RESUME_FLAG_KEYS:
                        oooi.pop(k, None)
            if fr._count_completed_legs_unlocked(state) > 0:
                state["on_break"] = True
                if not state.get("break_started_ts"):
                    state["break_started_ts"] = time.time()
            fr._save_active_rotation_to_disk_unlocked(state)
    delete_checkpoint(path_override)
    with _RT_LOCK:
        _RT["notice"] = None
        _RT["pending"] = None
        _RT["tracked"] = None
        _RT["last_sig"] = None
    return {"status": "ok"}


def discard(path_override: Optional[str] = None) -> None:
    """The whole rotation was discarded: its checkpoint goes too."""
    delete_checkpoint(path_override)
    with _RT_LOCK:
        _RT["notice"] = None
        _RT["pending"] = None
        _RT["tracked"] = None
        _RT["last_sig"] = None
