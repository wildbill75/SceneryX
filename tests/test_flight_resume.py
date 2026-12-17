"""Flight resume: a leg in progress survives SceneryX being closed (and, later, MSFS being restarted).

The whole pipeline runs for real on simulated flights from oooi_replay: checkpoint files, matching with
the live aircraft, the rotation clock / OOOI tracker after the pick-up, and the logbook write at IN
(into a temporary logbook.db). Nothing here touches %APPDATA%: it is pointed at a temp folder.
"""
import copy
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import oooi_replay  # noqa: E402
import flight_remote_server as fr  # noqa: E402
import flight_resume  # noqa: E402

MSFS_A = (4242, 133_000_000_000_000_000)   # (pid, start time) of the MSFS that was flying
MSFS_B = (5151, 133_000_000_900_000_000)   # another MSFS process (restarted sim)
TAIL = "F-TEST"


def _checkpoint_body(**over):
    last = {"lat": 48.0, "lon": 2.0, "on_ground": False, "aircraft": "Airbus A320neo", "atc_id": TAIL,
            "abs_sec": 1000.0, "fuel_kg": 4000.0}
    body = {
        "saved_wall": 1_800_000_000.0, "msfs": {"pid": MSFS_A[0], "start": MSFS_A[1]}, "leg_index": 0,
        "last": last,
        "rotation": {"legs": [{"dep_icao": "LFPG", "arr_icao": "EGLL"}],
                     "oooi_by_leg": {"0": {"out_min": 400, "off_min": 410, "on_min": None}}},
    }
    body.update(over)
    return body


def _live(**over):
    d = {"lat": 48.0, "lon": 2.0, "on_ground": False, "aircraft": "Airbus A320neo", "atc_id": TAIL,
         "absolute_time_sec": 1000.0 + 300.0, "fuel_total_kg": 3900.0, "ground_speed_kts": 400.0}
    d.update(over)
    return d


class CheckpointFileTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, "ckpt.json")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_round_trip(self):
        self.assertTrue(flight_resume.write_checkpoint(_checkpoint_body(seq=1), self.path))
        got = flight_resume.load_checkpoint(self.path)
        self.assertEqual(got["seq"], 1)
        self.assertEqual(got["last"]["atc_id"], TAIL)

    def test_corrupt_current_falls_back_to_previous_generation(self):
        flight_resume.write_checkpoint(_checkpoint_body(seq=1), self.path)
        flight_resume.write_checkpoint(_checkpoint_body(seq=2), self.path)
        self.assertEqual(flight_resume.load_checkpoint(self.path)["seq"], 2)
        with open(self.path, "r+", encoding="utf-8") as fh:  # half-written file
            fh.truncate(40)
        self.assertEqual(flight_resume.load_checkpoint(self.path)["seq"], 1)

    def test_edited_file_is_not_trusted(self):
        flight_resume.write_checkpoint(_checkpoint_body(seq=1), self.path)
        with open(self.path, encoding="utf-8") as fh:
            txt = fh.read()
        with open(self.path, "w", encoding="utf-8") as fh:
            fh.write(txt.replace('"F-TEST"', '"F-EVIL"'))
        self.assertIsNone(flight_resume.load_checkpoint(self.path))

    def test_delete_removes_both_generations(self):
        flight_resume.write_checkpoint(_checkpoint_body(seq=1), self.path)
        flight_resume.write_checkpoint(_checkpoint_body(seq=2), self.path)
        self.assertTrue(flight_resume.delete_checkpoint(self.path))
        self.assertIsNone(flight_resume.load_checkpoint(self.path))


class MatchingTest(unittest.TestCase):
    def ev(self, live=None, ckpt=None, ident=MSFS_A, now=1_800_000_300.0):
        return flight_resume.evaluate_candidate(ckpt or _checkpoint_body(), live or _live(), ident, now_wall=now)

    def test_same_process_same_aircraft_is_picked_up_automatically(self):
        r = self.ev(_live(lat=48.6))
        self.assertEqual((r["verdict"], r["same_process"]), ("auto", True))

    def test_other_aircraft_is_rejected(self):
        self.assertEqual(self.ev(_live(atc_id="G-OTHR"))["verdict"], "reject")
        self.assertEqual(self.ev(_live(atc_id="", aircraft="Cessna 172"), _checkpoint_body(last={**_checkpoint_body()["last"], "atc_id": ""}))["verdict"], "reject")

    def test_too_far_for_the_time_elapsed_is_rejected(self):
        r = self.ev(_live(lat=52.0), now=1_800_000_060.0)  # 240 NM away after one minute
        self.assertEqual(r["verdict"], "reject")
        self.assertTrue(any(x.startswith("position_mismatch") for x in r["reasons"]))

    def test_restarted_msfs_needs_the_pilot(self):
        r = self.ev(_live(lat=48.1, absolute_time_sec=1005.0), ident=MSFS_B, now=1_800_003_600.0)
        self.assertEqual((r["verdict"], r["same_process"]), ("prompt", False))
        self.assertEqual(r["gap_sim_sec"], 5.0)

    def test_restarted_msfs_far_from_the_checkpoint_is_rejected(self):
        self.assertEqual(self.ev(_live(lat=49.5, absolute_time_sec=1005.0), ident=MSFS_B, now=1_800_003_600.0)["verdict"], "reject")

    def test_unreadable_msfs_identity_uses_the_sim_clock(self):
        running = self.ev(_live(absolute_time_sec=1000.0 + 3600.0), ident=None, now=1_800_003_600.0)
        reloaded = self.ev(_live(absolute_time_sec=1002.0), ident=None, now=1_800_003_600.0)
        self.assertEqual(running["verdict"], "auto")
        self.assertEqual(reloaded["verdict"], "prompt")

    def test_expired_checkpoint_is_rejected(self):
        self.assertEqual(self.ev(now=1_800_000_000.0 + 8 * 86400)["verdict"], "reject")

    def test_landing_during_the_gap_is_detected(self):
        r = self.ev(_live(lat=48.0, on_ground=True, ground_speed_kts=0.0))
        self.assertEqual(r["verdict"], "auto")
        self.assertTrue(r["landing_during_gap"])


class LiveFlightTest(unittest.TestCase):
    """LFPG -> EGLL flown with the real rotation tracker, SceneryX 'closed' in the middle."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.ckpt = os.path.join(self.tmp, "ckpt.json")
        self.db = os.path.join(self.tmp, "logbook.db")
        self._env = mock.patch.dict(os.environ, {"APPDATA": self.tmp})
        self._env.start()
        self._saved_state = copy.deepcopy(fr._DISPATCH_ROTATION_STATE)
        flight_resume._reset_runtime_for_tests()
        flight_resume._IDENTITY_CACHE.update({"ts": 0.0, "value": None})
        self.clock = oooi_replay.Clock()
        self.items = list(oooi_replay.flight_profile("LFPG", "EGLL"))
        self.stack = [
            mock.patch.object(fr.time, "time", lambda: self.clock.wall),
            mock.patch.object(fr, "_get_simconnect_client", lambda *a, **k: None),
            mock.patch.object(fr, "_get_live_simconnect_data", lambda *a, **k: {"connected": False}),
            mock.patch.object(flight_resume, "get_msfs_identity", lambda: MSFS_A),
        ]
        for p in self.stack:
            p.start()
        self.set_state(oooi_replay.make_state(route=("LFPG", "EGLL")))
        fr._DISPATCH_ROTATION_STATE["_test_logbook_db_path"] = self.db
        self.session = "session-1"

    def tearDown(self):
        for p in reversed(self.stack):
            p.stop()
        self._env.stop()
        fr._DISPATCH_ROTATION_STATE.clear()
        fr._DISPATCH_ROTATION_STATE.update(self._saved_state)
        flight_resume._reset_runtime_for_tests()
        shutil.rmtree(self.tmp, ignore_errors=True)

    # --- helpers -----------------------------------------------------------------
    @staticmethod
    def set_state(new):
        fr._DISPATCH_ROTATION_STATE.clear()
        fr._DISPATCH_ROTATION_STATE.update(new)

    def telem(self, ov):
        return oooi_replay.telem_at(self.clock, atc_id=TAIL, sim_session_id=self.session, **ov)

    def fly(self, i0, i1, checkpoint=True):
        for step, ov in self.items[i0:i1]:
            self.clock.advance(step)
            t = self.telem(dict(ov))
            with fr._DISPATCH_ROTATION_LOCK:
                fr._refresh_rotation_clock_and_oooi_unlocked(fr._DISPATCH_ROTATION_STATE, sim_telem=t, now_utc=self.clock.now())
            if checkpoint:
                flight_resume.maintain_checkpoint(t, self.ckpt, now_mono=self.clock.wall)

    def skip(self, i0, i1):
        """SceneryX is closed while the sim flies items[i0:i1]."""
        for step, _ in self.items[i0:i1]:
            self.clock.advance(step)

    def restart_scenery_x(self, new_session="session-1"):
        """A fresh SceneryX process: empty rotation, no memory of the flight, SimConnect connects again."""
        fr._DISPATCH_ROTATION_STATE.clear()
        with fr._DISPATCH_ROTATION_LOCK:
            fr._reset_rotation_state_unlocked()
        flight_resume._reset_runtime_for_tests()
        self.session = new_session

    def reconnect(self, ov, identity=MSFS_A, ticks=3):
        res = None
        for _ in range(ticks):
            self.clock.advance(0.5, 0.5)
            t = self.telem(dict(ov))
            res = flight_resume.check_for_resumable_flight(t, self.ckpt, db_path=self.db, msfs_identity=identity, now_wall=self.clock.wall)
        return res

    def first_index(self, pred, start=0):
        return next(i for i in range(start, len(self.items)) if pred(self.items[i][1]))

    def logbook_rows(self):
        if not os.path.isfile(self.db):
            return []
        conn = sqlite3.connect(self.db)
        conn.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in conn.execute("SELECT * FROM flights")]
        finally:
            conn.close()

    def oooi0(self):
        return fr._DISPATCH_ROTATION_STATE["oooi_by_leg"]["0"]

    def cruise_index(self):
        return self.first_index(lambda ov: ov.get("on_ground") is False and ov.get("agl_ft", 0) > 20000)

    # --- scenarios ---------------------------------------------------------------
    def test_checkpoint_is_written_only_while_a_leg_is_in_progress(self):
        i = self.cruise_index()
        self.fly(0, 20)  # parked at the gate
        self.assertIsNone(flight_resume.load_checkpoint(self.ckpt))
        self.fly(20, i + 5)
        ck = flight_resume.load_checkpoint(self.ckpt)
        self.assertIsNotNone(ck)
        self.assertEqual(ck["leg_index"], 0)
        self.assertEqual(ck["phase"], "AIRBORNE")
        self.assertEqual(ck["last"]["atc_id"], TAIL)
        self.assertEqual(ck["msfs"], {"pid": MSFS_A[0], "start": MSFS_A[1]})
        self.assertIsNotNone(ck["rotation"]["oooi_by_leg"]["0"]["off_min"])

    def test_restart_scenery_x_in_cruise_then_land_normally(self):
        i = self.cruise_index()
        self.fly(0, i + 10)
        out_before, off_before = self.oooi0()["out_hhmm"], self.oooi0()["off_hhmm"]
        self.assertTrue(out_before and off_before)
        airborne_before = self.oooi0()["airborne_sec"]
        # SceneryX closed for 10 minutes, the sim keeps flying
        flight_resume.write_now(self.ckpt, telem=self.telem(dict(self.items[i + 9][1])))
        gap_items = 20
        self.skip(i + 10, i + 10 + gap_items)
        self.restart_scenery_x()
        res = self.reconnect(self.items[i + 10 + gap_items][1])
        self.assertEqual(res["status"], "resumed", res)
        self.assertEqual(res["notice"]["kind"], "reattached")
        st = fr._DISPATCH_ROTATION_STATE
        self.assertTrue(st["has_rotation"])
        o = self.oooi0()
        self.assertEqual((o["out_hhmm"], o["off_hhmm"]), (out_before, off_before))
        self.assertTrue(o["resumed"])
        self.assertGreaterEqual(o["airborne_sec"], airborne_before + 500)
        # the leg must survive the first ticks (no teleport / new session wipe)
        self.fly(i + 10 + gap_items, len(self.items), checkpoint=True)
        rows = self.logbook_rows()
        self.assertEqual(len(rows), 1, "the resumed leg must reach the logbook through the normal IN path")
        self.assertEqual((rows[0]["resumed"], rows[0]["landing_unobserved"], rows[0]["leaderboard_excluded"]), (1, 0, 0))
        self.assertIsNotNone(rows[0]["touchdown_fpm"])
        self.assertEqual(rows[0]["actual_out_utc"], out_before)
        self.assertIsNone(flight_resume.load_checkpoint(self.ckpt), "checkpoint is deleted once the leg is logged")

    def test_new_sim_session_after_restart_does_not_wipe_the_leg(self):
        i = self.cruise_index()
        self.fly(0, i + 10)
        self.skip(i + 10, i + 20)
        self.restart_scenery_x(new_session="session-7")
        self.assertEqual(self.reconnect(self.items[i + 20][1])["status"], "resumed")
        self.fly(i + 20, i + 60)
        o = self.oooi0()
        self.assertIsNotNone(o["off_min"])
        self.assertEqual(o["off_sim_session_id"], "session-7")
        self.assertTrue(o["was_airborne"])

    def test_landed_while_scenery_x_was_closed(self):
        i_td = self.first_index(lambda ov: ov.get("touchdown_fpm") is not None and ov.get("on_ground") is True)
        i_gate = self.first_index(lambda ov: ov.get("engines_running") is False and ov.get("on_ground") is not False, start=i_td)
        self.fly(0, i_td - 6)
        self.assertIsNone(self.oooi0()["on_min"])
        self.skip(i_td - 6, i_gate)
        self.restart_scenery_x()
        res = self.reconnect(self.items[i_gate][1])
        self.assertEqual(res["status"], "resumed", res)
        self.assertTrue(res["notice"]["landing_unobserved"])
        self.fly(i_gate, len(self.items))
        rows = self.logbook_rows()
        self.assertEqual(len(rows), 1, "an unobserved landing is still logged")
        r = rows[0]
        self.assertEqual((r["resumed"], r["landing_unobserved"], r["leaderboard_excluded"]), (1, 1, 1))
        self.assertIsNone(r["touchdown_fpm"], "no touchdown rate was ever measured")
        import leaderboard_sync
        prof = leaderboard_sync.compute_local_pilot_profile(db_path=self.db, profile_path=os.path.join(self.tmp, "lb.json"))
        self.assertEqual(prof["total_flights"], 0, "kept out of the online ranking")

    def test_other_aircraft_is_not_picked_up(self):
        i = self.cruise_index()
        self.fly(0, i + 10)
        self.restart_scenery_x()
        t_ok = self.telem(dict(self.items[i + 10][1]))
        t_ok["atc_id"], t_ok["aircraft"] = "G-ELSE", "Cessna 172"
        for _ in range(3):
            out = flight_resume.check_for_resumable_flight(t_ok, self.ckpt, db_path=self.db, msfs_identity=MSFS_A, now_wall=self.clock.wall)
        self.assertIsNone(out)
        self.assertFalse(fr._DISPATCH_ROTATION_STATE["has_rotation"])

    def test_restarted_msfs_is_proposed_not_applied(self):
        i = self.cruise_index()
        self.fly(0, i + 10)
        self.restart_scenery_x(new_session="session-2")
        out = self.reconnect(self.items[i + 10][1], identity=MSFS_B)
        self.assertEqual(out, {"status": "pending"})
        self.assertFalse(fr._DISPATCH_ROTATION_STATE["has_rotation"], "waits for the pilot's answer")
        self.assertEqual(flight_resume.get_status()["pending"]["summary"]["arr_icao"], "EGLL")
        self.assertIsNotNone(flight_resume.load_checkpoint(self.ckpt), "checkpoint kept")

    def test_abandon_forgets_the_leg_and_writes_nothing(self):
        i = self.cruise_index()
        self.fly(0, i + 10)
        self.restart_scenery_x()
        self.assertEqual(self.reconnect(self.items[i + 10][1])["status"], "resumed")
        flight_resume.abandon(self.ckpt)
        o = self.oooi0()
        self.assertIsNone(o["out_min"])
        self.assertIsNone(o["off_min"])
        self.assertNotIn("resumed", o)
        self.assertIsNone(flight_resume.load_checkpoint(self.ckpt))
        self.assertIsNone(flight_resume.get_status()["notice"])
        self.fly(i + 10, i + 30)
        self.assertEqual(self.logbook_rows(), [])

    def test_leg_already_in_the_logbook_is_not_resumed(self):
        i = self.cruise_index()
        self.fly(0, i + 10)
        ck = flight_resume.load_checkpoint(self.ckpt)
        # the whole flight finishes normally (logbook written), but an old checkpoint file is still around
        self.fly(i + 10, len(self.items), checkpoint=False)
        self.assertEqual(len(self.logbook_rows()), 1)
        flight_resume.write_checkpoint(ck, self.ckpt)
        self.restart_scenery_x()
        out = self.reconnect(self.items[i + 10][1])
        self.assertEqual(out["status"], "stale")
        self.assertIsNone(flight_resume.load_checkpoint(self.ckpt))
        self.assertEqual(len(self.logbook_rows()), 1)

    def test_closing_scenery_x_checkpoints_before_the_leg_is_wiped(self):
        i = self.cruise_index()
        self.fly(0, i + 10)
        t = self.telem(dict(self.items[i + 10][1]))
        with mock.patch.object(fr, "_get_live_simconnect_data", lambda *a, **k: t), \
                mock.patch.object(flight_resume, "get_checkpoint_path", lambda p=None: self.ckpt):
            fr.cleanup_active_rotation_on_exit(path_override=os.path.join(self.tmp, "active_rotation.json"))
        ck = flight_resume.load_checkpoint(self.ckpt)
        self.assertIsNotNone(ck["rotation"]["oooi_by_leg"]["0"]["off_min"], "the leg in progress was saved on exit")


if __name__ == "__main__":
    unittest.main()
