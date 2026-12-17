"""The departure clock the pilot picks (REAL / SIM) must win over an older SimBrief OFP.

Replays the test flights of 16 Dec 2026: MSFS clock at 12:18Z while the real UTC is 17:39Z.
REAL is the default and stays REAL in the cockpit: STD 18:09Z (real UTC + 30 min), sent as such to
SimBrief, with a warning offering SYNC TO SIM CLOCK or setting the MSFS clock to the real UTC.
When an OFP was made for the MSFS clock (12:48Z) and the pilot then picks REAL, the schedule must move
to 18:09Z and stay there; the OFP is flagged as planned for another time until the leg is sent to
SimBrief again. SYNC TO SIM CLOCK goes back to the MSFS clock.
"""
import copy
import os
import sys
import unittest
from contextlib import ExitStack
from datetime import datetime, timezone
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import flight_remote_server as fr  # noqa: E402

REAL_NOW = datetime(2026, 12, 16, 17, 39, 0, tzinfo=timezone.utc)
SIM_ZULU_SEC = 12 * 3600 + 18 * 60


class _FrozenDatetime(datetime):
    @classmethod
    def now(cls, tz=None):
        return REAL_NOW if tz is not None else REAL_NOW.replace(tzinfo=None)


def _sim_telem():
    return {
        "connected": True, "in_flight": True, "aircraft": "Airbus A320neo",
        "zulu_time_sec": SIM_ZULU_SEC, "zulu_year": 2026, "zulu_month": 12, "zulu_day": 16,
        "sim_rate": 1.0, "is_paused": False, "on_ground": True, "ground_speed_kts": 0.0,
        "agl_ft": 0.0, "parking_brake": True, "engines_running": False,
        "lat": 48.7233, "lon": 2.3794, "sim_session_id": "session-1",
    }


def _ofp(sched_out, generated):
    return {
        "time_generated": generated, "orig_icao": "LFPO", "dest_icao": "LFMN", "altn_icao": "LFML",
        "flight_number": "7283", "airline_icao": "EJU", "callsign": "EJU7283",
        "ete_seconds": 75 * 60, "ete_str": "01:15", "taxi_out_seconds": 15 * 60, "taxi_out_min": 15,
        "taxi_in_seconds": 6 * 60, "taxi_in_min": 6, "sched_out_utc": sched_out,
    }


def _payload(time_mode, pinned_real=False, force=False, active_ofp=None):
    return {
        "has_rotation": True, "rotation_id": "rot_eju7283", "total_legs": 1,
        "aircraft_name": "Airbus A320neo", "icao_type": "A20N", "basetype": "A20N",
        "airline_icao": "EJU", "time_mode": time_mode, "custom_hhmm": "",
        "user_pinned_real_clock": pinned_real, "turnaround_min": 45,
        "schedule_anchored": False, "sim_clock_pending": False, "force_reanchor": force,
        "active_ofp_leg_index": 0 if active_ofp else -1, "dispatched_legs": [0] if active_ofp else [],
        "active_ofp": active_ofp, "ofp_by_leg": {"0": active_ofp} if active_ofp else {},
        "legs": [{
            "leg_index": 0, "leg_number": 1, "dep_icao": "LFPO", "arr_icao": "LFMN",
            "dep_lat": 48.7233, "dep_lon": 2.3794, "arr_lat": 43.6584, "arr_lon": 7.2159,
            "airline_icao": "EJU", "flight_number": "7283", "callsign": "EJU 7283",
            "distance_nm": 370, "duration_min": 90, "duration_str": "1h30",
        }],
    }


class DepartureClockModes(unittest.TestCase):
    def setUp(self):
        self._saved_state = copy.deepcopy(fr._DISPATCH_ROTATION_STATE)
        self._saved_ofp = copy.deepcopy(fr._LATEST_SIMBRIEF_OFP_BRIEFING)
        fr._reset_rotation_state_unlocked()
        fr._LATEST_SIMBRIEF_OFP_BRIEFING = None
        self.clock_writes = []
        self.stack = ExitStack()
        st = self.stack
        st.enter_context(mock.patch.object(fr, "datetime", _FrozenDatetime))
        st.enter_context(mock.patch.object(fr.time, "time", lambda: REAL_NOW.timestamp()))
        st.enter_context(mock.patch.object(fr, "_get_live_simconnect_data", lambda *a, **k: _sim_telem()))
        for name in (
            "_save_active_rotation_to_disk_unlocked", "_delete_active_rotation_file",
            "_hydrate_completed_legs_from_logbook_unlocked", "_finalize_incomplete_rotation_if_needed_unlocked",
            "_ensure_leg_metars_cached", "_request_immediate_telemetry_snapshot_refresh",
            "_sync_foqa_monitor_for_leg", "_capture_live_foqa_snapshot", "_finalize_completed_leg_to_logbook_unlocked",
        ):
            st.enter_context(mock.patch.object(fr, name, lambda *a, **k: None))
        st.enter_context(mock.patch.object(fr, "_get_simconnect_client", lambda *a, **k: None))

    def tearDown(self):
        self.stack.close()
        fr._DISPATCH_ROTATION_STATE.clear()
        fr._DISPATCH_ROTATION_STATE.update(self._saved_state)
        fr._LATEST_SIMBRIEF_OFP_BRIEFING = self._saved_ofp

    def _tick(self):
        with fr._DISPATCH_ROTATION_LOCK:
            fr._refresh_rotation_clock_and_oooi_unlocked(fr._DISPATCH_ROTATION_STATE, sim_telem=_sim_telem())

    def _leg0(self):
        return fr._DISPATCH_ROTATION_STATE["legs"][0]

    def test_real_is_the_default_and_stays_real_in_the_cockpit(self):
        fr.update_dispatch_rotation_state(_payload("REAL"))
        for _ in range(3):
            self._tick()
        st = fr._DISPATCH_ROTATION_STATE
        self.assertEqual(st["time_mode"], "REAL")
        self.assertEqual(self._leg0()["effective_std_hhmm"], "18:09")
        self.assertEqual(st["clock_mismatch"]["code"], "SIM_DIFFERS_FROM_REAL")
        self.assertTrue(st["clock_mismatch"]["can_set_sim_clock"])
        self.assertEqual(fr.compute_next_leg_simbrief_eobt(0)["dep_hhmm"], "18:09")

    def _plan_on_sim_clock_and_dispatch(self):
        """The schedule on the MSFS clock (what the 2.0.3 exe did by itself) and the leg sent to
        SimBrief with STD 12:48Z."""
        fr.update_dispatch_rotation_state(_payload("SIM", force=True))
        self._tick()
        self.assertEqual(fr._DISPATCH_ROTATION_STATE["time_mode"], "SIM")
        self.assertEqual(self._leg0()["effective_std_hhmm"], "12:48")
        ofp = _ofp("12:48", 1_797_000_000)
        fr.sync_latest_simbrief_ofp_briefing(ofp, preferred_leg_idx=0)
        self.assertEqual(self._leg0()["effective_std_hhmm"], "12:48")
        return ofp

    def test_real_wins_over_an_ofp_planned_on_the_sim_clock(self):
        ofp = self._plan_on_sim_clock_and_dispatch()

        # The pilot picks REAL in the departure clock popover.
        fr.update_dispatch_rotation_state(_payload("REAL", pinned_real=True, force=True, active_ofp=ofp))
        self._tick()
        st = fr._DISPATCH_ROTATION_STATE
        self.assertEqual(st["time_mode"], "REAL")
        self.assertEqual(self._leg0()["effective_std_hhmm"], "18:09")
        self.assertEqual(self._leg0()["original_scheduled_std_hhmm"], "18:09")
        self.assertIsNone(self._leg0().get("simbrief_std_min"))
        self.assertEqual(self._leg0().get("ofp_std_stale_hhmm"), "12:48")
        mm = st["clock_mismatch"]
        self.assertEqual(mm["code"], "SIM_DIFFERS_FROM_REAL")
        self.assertTrue(mm["can_sync_to_sim"])
        self.assertTrue(mm["can_set_sim_clock"])

        # Later pushes of the same rotation and new reads of the same OFP do not bring 12:48Z back.
        fr.update_dispatch_rotation_state(_payload("REAL", pinned_real=True, active_ofp=ofp))
        fr.sync_latest_simbrief_ofp_briefing(ofp, preferred_leg_idx=0)
        self._tick()
        self.assertEqual(self._leg0()["effective_std_hhmm"], "18:09")
        self.assertEqual(st["time_mode"], "REAL")

        # The SimBrief request for this leg now asks for 18:09Z.
        eobt = fr.compute_next_leg_simbrief_eobt(0)
        self.assertEqual(eobt["dep_hhmm"], "18:09")

        # A new OFP made for 18:09Z is followed again and clears the warning.
        fr.sync_latest_simbrief_ofp_briefing(_ofp("18:09", 1_797_020_000), preferred_leg_idx=0)
        self._tick()
        self.assertEqual(self._leg0()["effective_std_hhmm"], "18:09")
        self.assertEqual(self._leg0().get("simbrief_std_hhmm"), "18:09")
        self.assertFalse(self._leg0().get("ofp_std_stale_hhmm"))

    def test_sync_to_sim_goes_back_to_the_msfs_clock(self):
        ofp = self._plan_on_sim_clock_and_dispatch()
        fr.update_dispatch_rotation_state(_payload("REAL", pinned_real=True, force=True, active_ofp=ofp))
        self._tick()
        self.assertEqual(self._leg0()["effective_std_hhmm"], "18:09")

        res = fr.sync_dispatch_rotation_to_sim_clock(sim_telem=_sim_telem(), now_utc=REAL_NOW)
        self.assertEqual(res["status"], "ok")
        st = fr._DISPATCH_ROTATION_STATE
        self.assertEqual(st["time_mode"], "SIM")
        self.assertEqual(self._leg0()["effective_std_hhmm"], "12:48")
        # The 12:48Z OFP matches the MSFS clock again: no warning.
        self.assertFalse(self._leg0().get("ofp_std_stale_hhmm"))

    def test_set_msfs_clock_to_real_utc(self):
        self._plan_on_sim_clock_and_dispatch()
        fr.update_dispatch_rotation_state(_payload("REAL", pinned_real=True, force=True))
        self._tick()

        class FakeClient:
            def __init__(self, sink):
                self.sink = sink

            def set_sim_zulu_time(self, hh, mm):
                self.sink.append((hh, mm))
                return True

        fake_fpt = mock.Mock()
        fake_fpt.SIMCONNECT_CLIENT = FakeClient(self.clock_writes)
        with mock.patch.dict(sys.modules, {"flight_perf_tracker": fake_fpt}):
            res = fr.set_sim_clock_to_custom_std(now_utc=REAL_NOW)
        self.assertEqual(res["status"], "ok")
        self.assertEqual(self.clock_writes, [(17, 39)])
        self.assertEqual(res["set_hhmm"], "17:39")


if __name__ == "__main__":
    unittest.main()
