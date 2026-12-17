"""Freezes the rotation clock / OOOI tracker on simulated flights (review item P3-1).

Each scenario in tests/oooi_replay.py is replayed tick by tick through
flight_remote_server._refresh_rotation_clock_and_oooi_unlocked. The whole state after
every tick is hashed and compared with tests/golden/oooi_replay.json, so splitting that
1,500-line function cannot change a single field without this test noticing.

If a behaviour change is intended, regenerate and review the readable summaries in the diff:
    python tests/test_oooi_replay.py --update
"""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import oooi_replay  # noqa: E402

GOLDEN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "golden", "oooi_replay.json")


def build_golden():
    out = {}
    for name in oooi_replay.SCENARIOS:
        hashes, checkpoints, effects = oooi_replay.run_scenario(name)
        out[name] = {"ticks": len(hashes), "hashes": hashes, "checkpoints": checkpoints, "side_effects": effects}
    return json.loads(json.dumps(out, sort_keys=True, default=str))


class OooiReplayTest(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        with open(GOLDEN, encoding="utf-8") as fh:
            cls.golden = json.load(fh)

    def _check(self, name):
        exp = self.golden[name]
        hashes, checkpoints, effects = oooi_replay.run_scenario(name)
        got = json.loads(json.dumps({"c": checkpoints, "e": effects}, sort_keys=True, default=str))
        for i, (a, b) in enumerate(zip(hashes, exp["hashes"])):
            if a != b:
                near = str((i // 40) * 40)
                self.fail(f"{name}: state differs from tick {i} on (checkpoint {near} now: "
                          f"{json.dumps(got['c'].get(near))[:800]})")
        self.assertEqual(len(hashes), exp["ticks"], f"{name}: number of ticks changed")
        self.assertEqual(got["e"], exp["side_effects"], f"{name}: logbook / disk / FOQA calls changed")
        self.assertEqual(got["c"], exp["checkpoints"], f"{name}: checkpoints changed")

    def test_two_legs_sim_time(self):
        self._check("two_legs_sim_time")

    def test_pause_and_sim_rate_x4(self):
        self._check("pause_and_sim_rate_x4")

    def test_rejected_takeoff_then_flight(self):
        self._check("rejected_takeoff_then_flight")

    def test_disconnect_in_flight(self):
        self._check("disconnect_in_flight")

    def test_real_time_late_departure(self):
        self._check("real_time_late_departure")

    def test_teleport_and_session_restart(self):
        self._check("teleport_and_session_restart")

    def test_short_hop_rejected_then_real(self):
        self._check("short_hop_rejected_then_real")

    def test_hub_spawn_at_second_leg_airport(self):
        self._check("hub_spawn_at_second_leg_airport")

    def test_break_native_pause_and_x8(self):
        self._check("break_native_pause_and_x8")

    def test_custom_time_mode(self):
        self._check("custom_time_mode")

    def test_x2_fine_ticks_and_post_resume(self):
        self._check("x2_fine_ticks_and_post_resume")

    def test_two_legs_with_resume_snap(self):
        self._check("two_legs_with_resume_snap")

    def test_msfs_pause_clock_frozen(self):
        self._check("msfs_pause_clock_frozen")

    def test_msfs_pause_clock_running(self):
        self._check("msfs_pause_clock_running")

    def test_every_scenario_is_tested(self):
        self.assertEqual(set(self.golden), set(oooi_replay.SCENARIOS))


if __name__ == "__main__":
    if "--update" in sys.argv:
        with open(GOLDEN, "w", encoding="utf-8") as fh:
            json.dump(build_golden(), fh, indent=1, sort_keys=True)
            fh.write("\n")
        print("golden replay updated")
    else:
        unittest.main()
