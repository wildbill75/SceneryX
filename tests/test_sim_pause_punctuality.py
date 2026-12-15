"""A pause in MSFS must not change the punctuality of the flight.

The rotation clock follows the sim clock. When MSFS freezes its clock during a pause, nothing is lost
and the schedule must stay put; when MSFS keeps its clock running (MSFS 2024), the schedule moves by
the time the clock ran, so the flight ends with the same delay as without the pause.
"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import oooi_replay  # noqa: E402
import flight_remote_server as fr  # noqa: E402


def _rewinding_pause(sim_obeys):
    """15-minute pause with the MSFS clock running; after the resume the sim clock goes back to the
    start of the pause if sim_obeys (what MSFS does when SceneryX sets ZULU_HOURS/MINUTES)."""
    calls = []

    def steps():
        paused_wall = 0.0
        done = False
        rewound = False
        for st, ov in oooi_replay.flight_profile("LFPG", "LSZH"):
            if not done and ov.get("on_ground") is False and ov.get("agl_ft", 0) > 20000:
                done = True
                for _ in range(30):
                    paused_wall += 30.0
                    yield 30, dict(ov, is_paused=True, ground_speed_kts=0.0, native_pause_accum_sec=paused_wall, _wall_sec=30)
            if calls and sim_obeys and not rewound:
                rewound = True
                st = st - 900  # MSFS clock set back by the 15 minutes it ran during the pause
            yield st, ov
    return steps, calls


def _run(kind, rewind_calls=None):
    """Flies LFPG-LSZH with the given pause kind; returns [(paused, STA, live punctuality)] per tick."""
    if isinstance(kind, tuple):
        steps, calls = kind
    else:
        steps, calls = oooi_replay._cruise_pause(kind), None
    name = f"_pause_{id(steps)}"
    oooi_replay.SCENARIOS[name] = {"steps": steps, "state": {"route": ("LFPG", "LSZH")}}
    seen = []
    real = fr._refresh_rotation_clock_and_oooi_unlocked

    def spy(state, sim_telem=None, now_utc=None):
        out = real(state, sim_telem=sim_telem, now_utc=now_utc)
        seen.append((bool(sim_telem.get("is_paused")), state["legs"][0].get("effective_sta_hhmm"), dict(state.get("live_punctuality") or {})))
        return out

    def fake_rewind(zulu_sec):
        calls.append(zulu_sec)
        return True

    try:
        with mock.patch.object(fr, "_refresh_rotation_clock_and_oooi_unlocked", spy), \
                mock.patch.object(fr, "_request_sim_clock_rewind", fake_rewind if calls is not None else (lambda z: False)):
            oooi_replay.run_scenario(name)
    finally:
        del oooi_replay.SCENARIOS[name]
    return seen


def _hhmm_to_min(s):
    h, m = s.split(":")
    return int(h) * 60 + int(m)


class SimPausePunctualityTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ref = _run(None)
        cls.frozen = _run("frozen")
        cls.running = _run("running")

    def _final_delta(self, seen):
        # last tick before completion that still carries a delay
        deltas = [lp.get("cumulative_delta_min") for _, _, lp in seen if lp.get("cumulative_delta_min") is not None]
        return deltas[-1]

    def test_frozen_clock_pause_keeps_schedule_and_delay(self):
        sta_ref = self.ref[-1][1]
        self.assertEqual(self.frozen[-1][1], sta_ref, "STA must not move when MSFS froze its clock")
        self.assertEqual(self._final_delta(self.frozen), self._final_delta(self.ref))

    def test_running_clock_pause_moves_schedule_by_the_pause_and_keeps_delay(self):
        sta_ref = _hhmm_to_min(self.ref[-1][1])
        sta_run = _hhmm_to_min(self.running[-1][1])
        self.assertEqual(sta_run - sta_ref, 15, "STA must move by the 15 minutes the clock ran during the pause")
        self.assertLessEqual(abs(self._final_delta(self.running) - self._final_delta(self.ref)), 1)

    def test_clock_is_held_during_the_pause_and_msfs_is_put_back(self):
        seen = _run(_rewinding_pause(sim_obeys=True))
        shown = {lp.get("effective_zulu_hhmm") for paused, _, lp in seen if paused}
        self.assertEqual(len(shown), 1, "the SceneryX clock must stop during the pause")
        self.assertEqual(seen[-1][1], self.ref[-1][1], "STA must not move when MSFS is put back to the pause time")
        self.assertEqual(self._final_delta(seen), self._final_delta(self.ref))

    def test_schedule_moves_when_msfs_ignores_the_clock_change(self):
        seen = _run(_rewinding_pause(sim_obeys=False))
        self.assertEqual(_hhmm_to_min(seen[-1][1]) - _hhmm_to_min(self.ref[-1][1]), 15)
        self.assertLessEqual(abs(self._final_delta(seen) - self._final_delta(self.ref)), 1)

    def test_clock_display_freezes_with_msfs(self):
        shown = {lp.get("effective_zulu_hhmm") for paused, _, lp in self.frozen if paused}
        self.assertEqual(len(shown), 1, "the clock shown must stop while MSFS has stopped its clock")


if __name__ == "__main__":
    unittest.main()
