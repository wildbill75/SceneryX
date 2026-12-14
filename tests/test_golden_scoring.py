"""Characterisation tests for FOQA grades and flight points (review item P3-1, step 1).

They freeze today's results on fixed inputs so the big scoring and dispatch functions can be
split later without changing a single grade or point. If a change of results is intended,
regenerate the snapshot and review its diff:
    python tests/test_golden_scoring.py --update
"""
import json
import os
import sys
import unittest

import flight_points_engine as fpe
import foqa_scoring as foqa

GOLDEN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "golden", "scoring.json")

LANDINGS = {
    "butter": {"touchdown_fpm": -95, "touchdown_g": 1.08, "touchdown_pitch_deg": 4.5, "touchdown_bank_deg": 0.3,
               "touchdown_ias_kt": 136, "centerline_offset_m": 0.6, "touchdown_distance_from_threshold_m": 400},
    "normal": {"touchdown_fpm": -180, "touchdown_g": 1.22, "touchdown_pitch_deg": 3.8, "touchdown_bank_deg": 1.2,
               "touchdown_ias_kt": 140, "centerline_offset_m": 2.5, "touchdown_distance_from_threshold_m": 520},
    "firm": {"touchdown_fpm": -340, "touchdown_g": 1.55, "touchdown_pitch_deg": 2.1, "touchdown_bank_deg": 2.8,
             "touchdown_ias_kt": 147, "centerline_offset_m": 6.0, "touchdown_distance_from_threshold_m": 900},
    "hard": {"touchdown_fpm": -620, "touchdown_g": 2.1, "touchdown_pitch_deg": 0.5, "touchdown_bank_deg": 5.5,
             "touchdown_ias_kt": 155, "centerline_offset_m": 12.0, "touchdown_distance_from_threshold_m": 1400},
    "crosswind_gusty": {"touchdown_fpm": -230, "touchdown_g": 1.3, "touchdown_pitch_deg": 3.0, "touchdown_bank_deg": 3.5,
                        "touchdown_ias_kt": 142, "centerline_offset_m": 4.0, "touchdown_distance_from_threshold_m": 600,
                        "wind_speed_kt": 24, "wind_gust_kt": 36, "crosswind_kt": 21},
    "tailstrike_risk": {"touchdown_fpm": -150, "touchdown_g": 1.2, "touchdown_pitch_deg": 9.5, "touchdown_bank_deg": 0.5,
                        "touchdown_ias_kt": 128},
    "not_a_landing": {"touchdown_fpm": 50},
    "empty": {},
}
SCORES = [None, 0, 54.9, 55, 67.9, 68, 73.9, 74, 79.9, 80, 84.9, 85, 89.9, 90, 95.9, 96, 100]
DURATIONS = [0, 10, 45, 75, 76, 120, 210, 211, 300, 420, 421, 600, 900, 1200]
ROTATIONS = {
    "single": [{"dep_icao": "LFPG", "arr_icao": "EGLL", "duration_min": 75}],
    "four_legs": [
        {"dep_icao": "LFPG", "arr_icao": "LSZH", "duration_min": 70},
        {"dep_icao": "LSZH", "arr_icao": "LGIR", "duration_min": 170},
        {"dep_icao": "LGIR", "arr_icao": "LSZH", "duration_min": 175},
        {"dep_icao": "LSZH", "arr_icao": "LFPG", "duration_min": 72},
    ],
}


def build_snapshot():
    snap = {
        "score_to_grade": {str(s): foqa.score_to_grade(s) for s in SCORES},
        "score_to_grade_max_B": {str(s): foqa.score_to_grade(s, "B") for s in SCORES},
        "score_to_plus_grade": {str(s): list(foqa.score_to_plus_grade(s)) for s in SCORES},
        "base_leg_points": {str(d): fpe.compute_base_leg_points(d) for d in DURATIONS},
        "rotation_multiplier": {str(n): fpe.get_rotation_multiplier(n) for n in range(0, 6)},
        "landing_report": {name: foqa.evaluate_landing_report(dict(ft)) for name, ft in LANDINGS.items()},
        "rotation_points": {name: fpe.estimate_rotation_points([dict(l) for l in legs], visited_icaos=[])
                            for name, legs in ROTATIONS.items()},
    }
    return json.loads(json.dumps(snap, sort_keys=True, default=str))


class GoldenScoringTest(unittest.TestCase):
    maxDiff = None

    def test_results_unchanged(self):
        with open(GOLDEN, encoding="utf-8") as fh:
            expected = json.load(fh)
        actual = build_snapshot()
        for section in expected:
            self.assertEqual(actual.get(section), expected[section], f"scoring changed in section '{section}'")


if __name__ == "__main__":
    if "--update" in sys.argv:
        with open(GOLDEN, "w", encoding="utf-8") as fh:
            json.dump(build_snapshot(), fh, indent=1, sort_keys=True)
            fh.write("\n")
        print("golden snapshot updated")
    else:
        unittest.main()
