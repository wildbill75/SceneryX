"""Ratchet on silent error handling (review item P3-2).

``except Exception: pass`` hides real bugs (a missing function, an unset variable) for months.
The app still has many of them; this test stops the number from growing. Each root module may
have at most the count recorded in silent_excepts_baseline.json. When you remove some, lower the
number (or run ``python tests/test_no_new_silent_excepts.py --update``). Instead of a silent
handler, log what you survive: ``except Exception as err: sx_log.swallowed("module.func", err)``.
"""
import ast
import glob
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASELINE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "silent_excepts_baseline.json")


def count_silent_excepts(path):
    with open(path, encoding="utf-8") as fh:
        tree = ast.parse(fh.read(), filename=path)
    n = 0
    for node in ast.walk(tree):
        if isinstance(node, ast.ExceptHandler):
            broad = node.type is None or (isinstance(node.type, ast.Name) and node.type.id in ("Exception", "BaseException"))
            if broad and len(node.body) == 1 and isinstance(node.body[0], (ast.Pass, ast.Continue)):
                n += 1
    return n


def current_counts():
    return {
        os.path.basename(p): count_silent_excepts(p)
        for p in sorted(glob.glob(os.path.join(ROOT, "*.py")))
    }


class NoNewSilentExceptsTest(unittest.TestCase):
    def test_counts_do_not_grow(self):
        with open(BASELINE, encoding="utf-8") as fh:
            baseline = json.load(fh)
        grown = {
            name: (count, baseline.get(name, 0))
            for name, count in current_counts().items()
            if count > baseline.get(name, 0)
        }
        self.assertEqual(grown, {}, "new silent 'except: pass' blocks (now, allowed); log them with sx_log.swallowed")


if __name__ == "__main__":
    if "--update" in sys.argv:
        with open(BASELINE, "w", encoding="utf-8") as fh:
            json.dump({k: v for k, v in current_counts().items() if v}, fh, indent=1, sort_keys=True)
            fh.write("\n")
        print("baseline updated")
    else:
        unittest.main()
