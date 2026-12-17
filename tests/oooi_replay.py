"""Simulated flights replayed through the rotation clock / OOOI tracker.

Used by tests/test_oooi_replay.py to freeze the behaviour of
flight_remote_server._refresh_rotation_clock_and_oooi_unlocked before it is split
into smaller functions. Everything is deterministic: the simulated clock drives
SimConnect Zulu time, the monotonic tick and time.time(); disk, logbook and FOQA
side effects are replaced by recorders.
"""
import copy
import hashlib
import json
import math
from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
from unittest import mock

import flight_remote_server as fr

T0 = datetime(2026, 6, 15, 7, 0, 0, tzinfo=timezone.utc)  # Zulu at the first tick
AIRPORTS = {
    "LFPG": (49.0097, 2.5479),
    "EGLL": (51.4700, -0.4543),
    "LSZH": (47.4647, 8.5492),
}
VOLATILE_KEYS = {"rotation_id"}


def _interp(a, b, f):
    return a + (b - a) * f


def make_state(route=("LFPG", "EGLL", "LFPG"), time_mode="SIM", turnaround_min=45, ete_min=55, custom_hhmm="06:50"):
    saved = copy.deepcopy(fr._DISPATCH_ROTATION_STATE)
    try:
        fr._reset_rotation_state_unlocked()
        state = copy.deepcopy(fr._DISPATCH_ROTATION_STATE)
    finally:
        fr._DISPATCH_ROTATION_STATE.clear()
        fr._DISPATCH_ROTATION_STATE.update(saved)
    legs = []
    for i in range(len(route) - 1):
        dep, arr = route[i], route[i + 1]
        legs.append({
            "dep_icao": dep, "arr_icao": arr,
            "dep_lat": AIRPORTS[dep][0], "dep_lon": AIRPORTS[dep][1],
            "arr_lat": AIRPORTS[arr][0], "arr_lon": AIRPORTS[arr][1],
            "airborne_ete_min": ete_min, "planned_block_min": ete_min + 25,
            "flight_number": f"SX{100 + i}", "airline_icao": "SXA",
        })
    state.update({
        "has_rotation": True, "rotation_id": "rot_test", "total_legs": len(legs), "legs": legs,
        "time_mode": time_mode, "turnaround_min": turnaround_min, "custom_hhmm": custom_hhmm if time_mode == "CUSTOM" else "",
        "aircraft_name": "Airbus A320neo", "icao_type": "A20N",
        "_test_sync_visits": False,
    })
    return state


class Clock:
    def __init__(self):
        self.sec = 0.0  # simulated seconds since T0 (wall clock follows the sim at 1x)
        self.wall = 1_800_000_000.0

    def advance(self, sim_sec, wall_sec=None):
        self.sec += sim_sec
        self.wall += sim_sec if wall_sec is None else wall_sec

    def now(self):
        return T0 + timedelta(seconds=self.sec)


def telem_at(clock, **kw):
    now = clock.now()
    t = {
        "connected": True, "in_flight": True, "aircraft": "Airbus A320neo",
        "zulu_time_sec": now.hour * 3600 + now.minute * 60 + now.second,
        "zulu_year": now.year, "zulu_month": now.month, "zulu_day": now.day,
        "absolute_time_sec": 63_000_000_000.0 + clock.sec,
        "sim_rate": 1.0, "is_paused": False, "on_ground": True,
        "ground_speed_kts": 0.0, "agl_ft": 0.0, "parking_brake": True, "engines_running": False,
        "lat": None, "lon": None, "fpm": 0.0, "sim_session_id": "session-1",
        "fuel_total_kg": 5200.0, "_test_mono_ts": clock.wall,
    }
    t.update(kw)
    return t


def flight_profile(dep, arr, block_gate_min=20, taxi_out_min=10, air_min=55, taxi_in_min=8, step=30,
                   rto=False, td_fpm=-160.0):
    """Yields (sim_seconds_to_advance, telemetry overrides) for one leg from gate to gate."""
    (la0, lo0), (la1, lo1) = AIRPORTS[dep], AIRPORTS[arr]
    for _ in range(int(block_gate_min * 60 / step)):
        yield step, dict(lat=la0, lon=lo0)
    for i in range(int(taxi_out_min * 60 / step)):
        yield step, dict(lat=la0 + 0.0001 * i, lon=lo0, ground_speed_kts=3.0 if i < 2 else 15.0,
                         parking_brake=False, engines_running=True)
    if rto:
        for gs in (90.0, 120.0, 60.0, 15.0, 5.0):
            yield step, dict(lat=la0 + 0.01, lon=lo0, ground_speed_kts=gs, parking_brake=False, engines_running=True)
        rto_lift = [(200.0, 150.0, 1500.0), (60.0, 100.0, -300.0)]
        for agl, gs, fpm in rto_lift:
            yield step, dict(lat=la0 + 0.015, lon=lo0, on_ground=False, agl_ft=agl, ground_speed_kts=gs, fpm=fpm,
                             parking_brake=False, engines_running=True)
        yield step, dict(lat=la0 + 0.016, lon=lo0, on_ground=True, agl_ft=0.0, ground_speed_kts=40.0, fpm=-100.0,
                         touchdown_fpm=-100.0, parking_brake=False, engines_running=True)
        for gs in (10.0, 0.0):
            yield step, dict(lat=la0 + 0.016, lon=lo0, ground_speed_kts=gs, parking_brake=False, engines_running=True)
    n_air = int(air_min * 60 / step)
    for i in range(n_air):
        f = (i + 1) / (n_air + 1)
        alt = min(35000.0, 3000.0 + 1200.0 * i) if f < 0.5 else min(35000.0, 3000.0 + 1200.0 * (n_air - i))
        fpm = 1800.0 if f < 0.25 else (-1500.0 if f > 0.75 else 0.0)
        yield step, dict(lat=_interp(la0, la1, f), lon=_interp(lo0, lo1, f), on_ground=False,
                         agl_ft=max(400.0, alt), ground_speed_kts=180.0 if f < 0.05 or f > 0.95 else 420.0,
                         fpm=fpm, parking_brake=False, engines_running=True)
    yield step, dict(lat=la1, lon=lo1, on_ground=False, agl_ft=60.0, ground_speed_kts=140.0, fpm=-700.0,
                     parking_brake=False, engines_running=True)
    yield step, dict(lat=la1, lon=lo1, on_ground=True, agl_ft=0.0, ground_speed_kts=130.0, fpm=td_fpm,
                     touchdown_fpm=td_fpm, foqa_touchdown_fpm=td_fpm, parking_brake=False, engines_running=True)
    for i in range(int(taxi_in_min * 60 / step)):
        yield step, dict(lat=la1 + 0.0001 * i, lon=lo1, ground_speed_kts=60.0 if i == 0 else 12.0,
                         parking_brake=False, engines_running=True)
    yield step, dict(lat=la1, lon=lo1, ground_speed_kts=0.0, parking_brake=True, engines_running=True)
    yield step, dict(lat=la1, lon=lo1, ground_speed_kts=0.0, parking_brake=True, engines_running=False)
    for _ in range(4):
        yield step, dict(lat=la1, lon=lo1)


def _canonical(state):
    def clean(v):
        if isinstance(v, dict):
            return {k: clean(x) for k, x in v.items() if k not in VOLATILE_KEYS}
        if isinstance(v, (list, tuple)):
            return [clean(x) for x in v]
        if isinstance(v, float):
            if math.isnan(v) or math.isinf(v):
                return str(v)
            return round(v, 6)
        if isinstance(v, datetime):
            return v.isoformat()
        return v
    return json.dumps(clean(state), sort_keys=True, default=str)


def run_scenario(name):
    """Runs one named scenario and returns (tick_hashes, checkpoints, side_effects)."""
    spec = SCENARIOS[name]
    clock = Clock()
    state = make_state(**spec.get("state", {}))
    effects = []

    def rec(label):
        def _f(*a, **k):
            leg = None
            for x in a:
                if isinstance(x, int) and not isinstance(x, bool):
                    leg = x
                    break
            effects.append([round(clock.sec), label, leg])
            return True
        return _f

    hashes, checkpoints = [], {}
    with ExitStack() as st:
        st.enter_context(mock.patch.object(fr.time, "time", lambda: clock.wall))
        st.enter_context(mock.patch.object(fr, "_save_active_rotation_to_disk_unlocked", rec("save")))
        st.enter_context(mock.patch.object(fr, "_delete_active_rotation_file", rec("delete_file")))
        st.enter_context(mock.patch.object(fr, "_finalize_completed_leg_to_logbook_unlocked", rec("logbook")))
        st.enter_context(mock.patch.object(fr, "_sync_foqa_monitor_for_leg", rec("foqa_sync")))
        st.enter_context(mock.patch.object(fr, "_capture_live_foqa_snapshot", lambda *a, **k: None))
        st.enter_context(mock.patch.object(fr, "_get_simconnect_client", lambda *a, **k: None))
        st.enter_context(mock.patch.object(fr, "_get_live_simconnect_data", lambda *a, **k: {"connected": False}))
        tick = 0
        for step_sec, overrides in spec["steps"]():
            wall = overrides.pop("_wall_sec", None)
            set_state = overrides.pop("_set_state", None)
            if set_state:
                state.update(set_state)
            clock.advance(step_sec, wall)
            telem = telem_at(clock, **overrides)
            fr._refresh_rotation_clock_and_oooi_unlocked(state, sim_telem=telem, now_utc=clock.now())
            canon = _canonical(state)
            hashes.append(hashlib.sha256(canon.encode()).hexdigest()[:16])
            if tick % 40 == 0:
                checkpoints[str(tick)] = summary(state)
            tick += 1
        checkpoints["final"] = summary(state)
    return hashes, checkpoints, effects


def summary(state):
    """Short readable view of a state, stored next to the hashes to help reading a failure."""
    oooi = state.get("oooi_by_leg") or {}
    lp = state.get("live_punctuality") or {}
    return {
        "active_leg": state.get("active_flight_leg_index"),
        "anchored": state.get("schedule_anchored"),
        "phases": [str((oooi.get(str(i)) or {}).get("phase")) for i in range(len(state.get("legs") or []))],
        "oooi": [[(oooi.get(str(i)) or {}).get(k) for k in ("out_hhmm", "off_hhmm", "on_hhmm", "in_hhmm")]
                 for i in range(len(state.get("legs") or []))],
        "std_sta": [[lg.get("effective_std_hhmm"), lg.get("effective_sta_hhmm")] for lg in state.get("legs") or []],
        "status": [lg.get("status") for lg in state.get("legs") or []],
        "punctuality": {k: lp.get(k) for k in sorted(lp) if isinstance(lp.get(k), (str, int, float, bool)) or lp.get(k) is None},
        "clock_mismatch": (state.get("clock_mismatch") or {}).get("code"),
        "on_break": state.get("on_break"),
    }


def _two_legs():
    yield from flight_profile("LFPG", "EGLL")
    for _ in range(int(40 * 60 / 30)):
        yield 30, dict(lat=AIRPORTS["EGLL"][0], lon=AIRPORTS["EGLL"][1])
    yield from flight_profile("EGLL", "LFPG", block_gate_min=5)


def _paused_and_x4():
    for step, ov in flight_profile("LFPG", "LSZH", air_min=50):
        if ov.get("on_ground") is False and ov.get("agl_ft", 0) > 20000 and not getattr(_paused_and_x4, "_done", False):
            # 10 minutes of MSFS pause in cruise (Zulu frozen, wall time runs), then 6 minutes at x4
            for _ in range(20):
                yield 0, dict(ov, is_paused=True, _wall_sec=30)
            for _ in range(12):
                yield 120, dict(ov, sim_rate=4.0, _wall_sec=30)
            _paused_and_x4._done = True
        yield step, ov
    _paused_and_x4._done = False


def _rejected_takeoff_then_flight():
    yield from flight_profile("LFPG", "EGLL", rto=True)


def _disconnect_in_flight():
    for i, (step, ov) in enumerate(flight_profile("LFPG", "EGLL", block_gate_min=5)):
        if 60 <= i < 70:
            yield step, dict(ov, connected=False)
        else:
            yield step, ov


def _real_mode_late_departure():
    yield from flight_profile("LFPG", "EGLL", block_gate_min=70)


def _teleport_and_session_restart():
    # GateFinder-style teleport at the gate, then a sim session restart in flight (leg kept resumable),
    # then the leg flown again after a 5-minute cold restart.
    la, lo = AIRPORTS["LFPG"]
    for _ in range(10):
        yield 30, dict(lat=la, lon=lo)
    yield 30, dict(lat=la + 0.4, lon=lo)
    yield 30, dict(lat=la, lon=lo)
    for i, (step, ov) in enumerate(flight_profile("LFPG", "EGLL", block_gate_min=2)):
        if i == 60:
            yield step, dict(ov, sim_session_id="session-2")
            for _ in range(12):
                yield 30, dict(lat=la, lon=lo, sim_session_id="session-2")
            break
        yield step, ov
    for step, ov in flight_profile("LFPG", "EGLL", block_gate_min=2):
        yield step, dict(ov, sim_session_id="session-2")


def _short_hop_rejected_then_real():
    # 2-minute hop: touchdown not accepted as a real flight (rolled back), then the real leg.
    la, lo = AIRPORTS["LFPG"]
    for _ in range(6):
        yield 30, dict(lat=la, lon=lo)
    for i in range(4):
        yield 30, dict(lat=la + 0.0002 * i, lon=lo, ground_speed_kts=15.0, parking_brake=False, engines_running=True)
    for i in range(4):
        yield 30, dict(lat=la + 0.02 * i, lon=lo, on_ground=False, agl_ft=800.0, ground_speed_kts=150.0, fpm=500.0,
                       parking_brake=False, engines_running=True)
    yield 30, dict(lat=la + 0.09, lon=lo, on_ground=True, agl_ft=0.0, ground_speed_kts=110.0, fpm=-200.0,
                   touchdown_fpm=-200.0, parking_brake=False, engines_running=True)
    for _ in range(4):
        yield 30, dict(lat=la + 0.09, lon=lo, ground_speed_kts=0.0, parking_brake=True, engines_running=False)
    yield from flight_profile("LFPG", "EGLL", block_gate_min=3)


def _hub_spawn_at_second_leg_airport():
    # Circular rotation LFPG-EGLL-LFPG-EGLL: the pilot spawns at EGLL first; tracker snaps to the EGLL leg.
    yield from flight_profile("EGLL", "LFPG", block_gate_min=10)


def _break_native_pause_and_x8():
    # Pilot break between legs, native ESC pauses counted by the sim, and a forbidden x8 sim rate.
    yield from flight_profile("LFPG", "EGLL", block_gate_min=5)
    la, lo = AIRPORTS["EGLL"]
    for i in range(20):
        ov = dict(lat=la, lon=lo, native_pause_accum_sec=float(i * 20))
        if i == 2:
            ov["_set_state"] = {"on_break": True, "break_started_ts": 1_800_000_000.0, "pause_mode": "timer_only"}
        if i == 14:
            ov["_set_state"] = {"on_break": False, "break_started_ts": None, "pause_mode": ""}
        yield 30, ov
    for step, ov in flight_profile("EGLL", "LFPG", block_gate_min=2):
        if ov.get("on_ground") is False and ov.get("agl_ft", 0) > 30000:
            ov = dict(ov, sim_rate=8.0)
        yield step, ov


def _x2_fine_ticks_and_post_resume():
    # Real app cadence (1 s ticks) at x2 in cruise, then a post-resume Live Time snap on the ground.
    done = False
    for step, ov in flight_profile("LFPG", "EGLL", block_gate_min=4):
        if not done and ov.get("on_ground") is False and ov.get("agl_ft", 0) > 30000:
            for _ in range(90):
                yield 2, dict(ov, sim_rate=2.0, _wall_sec=1)
            done = True
        yield step, ov
    la, lo = AIRPORTS["EGLL"]
    yield 30, dict(lat=la, lon=lo, _set_state={"post_resume_grace_until_ts": 1_800_000_000.0 + 10**6,
                                               "post_resume_zulu_anchor_sec": None,
                                               "post_resume_wall_elapsed_sec": 120.0})


def _two_legs_with_resume_snap():
    # Second leg prepared on the ground, the sim's Live Time jumps forward 2 minutes after a resume.
    yield from flight_profile("LFPG", "EGLL", block_gate_min=3)
    la, lo = AIRPORTS["EGLL"]
    now_z = None
    for i in range(6):
        ov = dict(lat=la, lon=lo)
        if i == 1:
            ov["_set_state"] = {"post_resume_grace_until_ts": 1_800_000_000.0 + 10**6,
                                "post_resume_zulu_anchor_sec": 0.0, "post_resume_wall_elapsed_sec": 300.0}
        yield 30, ov
    yield from flight_profile("EGLL", "LFPG", block_gate_min=3)


def _cruise_pause(kind):
    """LFPG-LSZH with a 15-minute MSFS pause in cruise, as the SimConnect client reports it.

    kind "frozen": MSFS stops its clock during the pause (Zulu frozen).
    kind "running": MSFS keeps its clock running during the pause (MSFS 2024 behaviour).
    kind None: same flight without the pause (reference for the tests).
    """
    def steps():
        paused_wall = 0.0
        done = False
        for st, ov in flight_profile("LFPG", "LSZH"):
            if kind and not done and ov.get("on_ground") is False and ov.get("agl_ft", 0) > 20000:
                done = True
                for _ in range(30):
                    paused_wall += 30.0
                    yield (0 if kind == "frozen" else 30), dict(
                        ov, is_paused=True, zulu_clock_frozen=(kind == "frozen"), ground_speed_kts=0.0,
                        native_pause_accum_sec=paused_wall, _wall_sec=30)
            if paused_wall:
                ov = dict(ov, native_pause_accum_sec=paused_wall)
            yield st, ov
    return steps


SCENARIOS = {
    "two_legs_sim_time": {"steps": _two_legs},
    "pause_and_sim_rate_x4": {"steps": _paused_and_x4, "state": {"route": ("LFPG", "LSZH")}},
    "rejected_takeoff_then_flight": {"steps": _rejected_takeoff_then_flight, "state": {"route": ("LFPG", "EGLL")}},
    "disconnect_in_flight": {"steps": _disconnect_in_flight, "state": {"route": ("LFPG", "EGLL")}},
    "real_time_late_departure": {"steps": _real_mode_late_departure, "state": {"route": ("LFPG", "EGLL"), "time_mode": "REAL"}},
    "teleport_and_session_restart": {"steps": _teleport_and_session_restart, "state": {"route": ("LFPG", "EGLL")}},
    "short_hop_rejected_then_real": {"steps": _short_hop_rejected_then_real, "state": {"route": ("LFPG", "EGLL")}},
    "hub_spawn_at_second_leg_airport": {"steps": _hub_spawn_at_second_leg_airport,
                                        "state": {"route": ("LFPG", "EGLL", "LFPG", "EGLL")}},
    "break_native_pause_and_x8": {"steps": _break_native_pause_and_x8},
    "x2_fine_ticks_and_post_resume": {"steps": _x2_fine_ticks_and_post_resume, "state": {"route": ("LFPG", "EGLL")}},
    "two_legs_with_resume_snap": {"steps": _two_legs_with_resume_snap},
    "msfs_pause_clock_frozen": {"steps": _cruise_pause("frozen"), "state": {"route": ("LFPG", "LSZH")}},
    "msfs_pause_clock_running": {"steps": _cruise_pause("running"), "state": {"route": ("LFPG", "LSZH")}},
    "custom_time_mode": {"steps": _rejected_takeoff_then_flight,
                         "state": {"route": ("LFPG", "EGLL"), "time_mode": "CUSTOM"}},
}
