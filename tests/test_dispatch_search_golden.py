"""Freezes Smart Dispatch search results on a fixed fake world (review item P3-1).

tests/dispatch_replay.py runs dispatch_engine.search_global_dispatch_flights with 17 filter
combinations (departure modes, destination scopes, aircraft / livery filters, 1-4 legs,
Surprise Me with and without logbook history, weather, night, charter, challenging airports).
The full result of each case is hashed and compared with tests/golden/dispatch_search.json.

If a change of results is intended, regenerate and review the summaries in the diff:
    python tests/test_dispatch_search_golden.py --update
"""
import hashlib
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dispatch_replay  # noqa: E402

GOLDEN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "golden", "dispatch_search.json")


def _digest(res):
    return hashlib.sha256(json.dumps(res, sort_keys=True).encode()).hexdigest()


def build_golden():
    out = {}
    for name in dispatch_replay.FILTER_CASES:
        res = dispatch_replay.run_case(name)
        out[name] = {"sha256": _digest(res), "summary": dispatch_replay.summary(res)}
    return out


class DispatchSearchGoldenTest(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        with open(GOLDEN, encoding="utf-8") as fh:
            cls.golden = json.load(fh)

    def test_every_case_is_frozen(self):
        self.assertEqual(set(self.golden), set(dispatch_replay.FILTER_CASES))

    def test_results_unchanged(self):
        for name in dispatch_replay.FILTER_CASES:
            with self.subTest(case=name):
                res = dispatch_replay.run_case(name)
                exp = self.golden[name]
                if _digest(res) != exp["sha256"]:
                    self.assertEqual(dispatch_replay.summary(res), exp["summary"], f"{name}: results changed")
                    self.fail(f"{name}: results changed (same first flights, different details)")


if __name__ == "__main__":
    if "--update" in sys.argv:
        with open(GOLDEN, "w", encoding="utf-8") as fh:
            json.dump(build_golden(), fh, indent=1, sort_keys=True)
            fh.write("\n")
        print("golden dispatch search updated")
    else:
        unittest.main()
