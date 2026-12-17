"""SceneryX's own PAUSE button in flight must not change the punctuality shown.

Replays the test flight of 17 Dec 2026: PAUSE pressed in the climb (the 3-minute pause made the live
arrival estimate jump 3 minutes early, +5 then -8 min after two pauses), with the MSFS 2024 clock
running during the pause. The button pauses MSFS; the rotation clock is held like for a native pause
and MSFS is set back to the time of the pause at the resume, or, when MSFS ignores that, the schedule
moves by the pause. Either way the live estimate right after the resume and the final punctuality are
those of the same flight without the pause.
"""
import copy
import os
import sys
import unittest
from contextlib import ExitStack
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import oooi_replay as r  # noqa: E402
import flight_remote_server as fr  # noqa: E402

PAUSE_SEC = 180


def _tick(clock, ov):
    telem = r.telem_at(clock, **ov)
    with fr._DISPATCH_ROTATION_LOCK:
        fr._refresh_rotation_clock_and_oooi_unlocked(fr._DISPATCH_ROTATION_STATE, sim_telem=telem, now_utc=clock.now())
    return telem


def _delta():
    return (fr._DISPATCH_ROTATION_STATE.get("live_punctuality") or {}).get("delta_min")


def _fly(pause_at_tick=None, sim_obeys=True):
    """Flies LFPG-LSZH; returns (live delta before the pause, live delta 10 s after the resume,
    delta at the gate, STA, rewind requests)."""
    clock = r.Clock()
    fr._DISPATCH_ROTATION_STATE.clear()
    fr._DISPATCH_ROTATION_STATE.update(r.make_state(route=("LFPG", "LSZH")))
    rewinds = []

    def fake_rewind(zulu_sec):
        rewinds.append(zulu_sec)
        return sim_obeys

    out = {"before": None, "after": None}
    with ExitStack() as es:
        es.enter_context(mock.patch.object(fr.time, "time", lambda: clock.wall))
        for name in ("_save_active_rotation_to_disk_unlocked", "_delete_active_rotation_file",
                     "_finalize_completed_leg_to_logbook_unlocked", "_sync_foqa_monitor_for_leg",
                     "_capture_live_foqa_snapshot", "_delete_saved_rotation_hold_file",
                     "_request_immediate_telemetry_snapshot_refresh"):
            es.enter_context(mock.patch.object(fr, name, lambda *a, **k: None))
        es.enter_context(mock.patch.object(fr, "_get_simconnect_client", lambda *a, **k: None))
        es.enter_context(mock.patch.object(fr, "_get_live_simconnect_data", lambda *a, **k: {"connected": False}))
        es.enter_context(mock.patch.object(fr, "_request_sim_clock_rewind", fake_rewind))
        tick = 0
        for step, ov in r.flight_profile("LFPG", "LSZH"):
            clock.advance(step)
            telem = _tick(clock, ov)
            tick += 1
            if tick != pause_at_tick:
                continue
            out["before"] = _delta()
            res = fr.pause_dispatch_rotation("full_sim", sim_telem=telem, now_utc=clock.now())
            assert res["status"] == "ok", res
            paused = dict(ov, is_paused=True, ground_speed_kts=0.0)
            clock.advance(1)
            telem = _tick(clock, paused)
            for _ in range(PAUSE_SEC // 10):
                clock.advance(10)  # MSFS 2024: the clock keeps running during the pause
                telem = _tick(clock, paused)
            fr.resume_dispatch_rotation(sim_telem=telem, now_utc=clock.now())
            _tick(clock, paused)  # MSFS takes a moment to leave the pause
            put_back = False
            for _ in range(10):
                clock.advance(1)
                _tick(clock, ov)
                if rewinds and sim_obeys and not put_back:
                    put_back = True
                    clock.sec -= PAUSE_SEC  # MSFS follows SceneryX back to the time of the pause
            out["after"] = _delta()
        st = fr._DISPATCH_ROTATION_STATE
        lg = st["legs"][0]
        return out["before"], out["after"], (lg.get("punctuality") or {}).get("delta_min"), lg.get("effective_sta_hhmm"), rewinds


def _min(hhmm):
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


class SceneryXPauseButton(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._saved = copy.deepcopy(fr._DISPATCH_ROTATION_STATE)
        cls.ref = _fly()

    @classmethod
    def tearDownClass(cls):
        fr._DISPATCH_ROTATION_STATE.clear()
        fr._DISPATCH_ROTATION_STATE.update(cls._saved)

    def _check(self, pause_at_tick, sim_obeys):
        before, after, final, sta, rewinds = _fly(pause_at_tick, sim_obeys)
        self.assertEqual(len(rewinds), 1, "SceneryX must ask MSFS to go back to the time of the pause")
        self.assertIsNotNone(before)
        self.assertLessEqual(abs(after - before), 1, f"live estimate jumped from {before} to {after} min")
        self.assertLessEqual(abs(final - self.ref[2]), 1)
        shift = _min(sta) - _min(self.ref[3])
        self.assertLessEqual(abs(shift - (0 if sim_obeys else PAUSE_SEC // 60)), 1, f"STA moved by {shift} min")

    def test_pause_in_the_climb_msfs_put_back(self):
        self._check(75, True)

    def test_pause_in_the_climb_msfs_ignores_the_clock_change(self):
        self._check(75, False)

    def test_pause_in_cruise_msfs_ignores_the_clock_change(self):
        self._check(110, False)


if __name__ == "__main__":
    unittest.main()
