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


def _run(kind):
    """Flies LFPG-LSZH with the given pause kind; returns (final leg, final punctuality, STA seen at each tick)."""
    steps = oooi_replay._cruise_pause(kind)
    name = f"_pause_{kind}"
    oooi_replay.SCENARIOS[name] = {"steps": steps, "state": {"route": ("LFPG", "LSZH")}}
    seen = []
    real = fr._refresh_rotation_clock_and_oooi_unlocked

    def spy(state, sim_telem=None, now_utc=None):
        out = real(state, sim_telem=sim_telem, now_utc=now_utc)
        seen.append((bool(sim_telem.get("is_paused")), state["legs"][0].get("effective_sta_hhmm"), dict(state.get("live_punctuality") or {})))
        return out

    try:
        with mock.patch.object(fr, "_refresh_rotation_clock_and_oooi_unlocked", spy):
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

    def test_clock_display_freezes_with_msfs(self):
        shown = {lp.get("effective_zulu_hhmm") for paused, _, lp in self.frozen if paused}
        self.assertEqual(len(shown), 1, "the clock shown must stop while MSFS has stopped its clock")


if __name__ == "__main__":
    unittest.main()
