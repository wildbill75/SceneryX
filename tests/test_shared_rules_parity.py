"""Rules that exist twice (Python and JavaScript, or two copies of the panel) must stay identical.

- Flight points: flight_points_engine.py says it matches web/app.js 1-to-1; the pure
  functions are run on both sides (JavaScript through Node.js, skipped if Node is missing).
- Widebody list: aircraft_rules.py and DISPATCH_WIDEBODY_TURNAROUND_ICAOS in web/app.js.
- In-game panel: web/in_game_panel (desktop preview) and sceneryx-ingame-panel (MSFS package)
  hold the same files, layout.json lists each package file with its size, and the package
  version follows the app version.
"""
import json
import os
import re
import shutil
import subprocess
import unittest

import aircraft_rules
import flight_points_engine as fpe

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP_JS = os.path.join(ROOT, "web", "app.js")
PANEL_PKG = os.path.join(ROOT, "sceneryx-ingame-panel")
PANEL_SRC = os.path.join(PANEL_PKG, "html_ui", "InGamePanels", "SceneryX_Remote")
PANEL_PREVIEW = os.path.join(ROOT, "web", "in_game_panel")


def _read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def _js_points_block():
    src = _read(APP_JS)
    start = src.index("const SCX_ROTATION_MULTIPLIERS_JS")
    end = src.index("function _getVisitedIcaoSetForPointsJS")
    return src[start:end]


WX_CASES = [
    None,
    {},
    {"flight_category": "VFR"},
    {"flight_category": "MVFR"},
    {"flight_category": "IFR"},
    {"flight_category": "LIFR"},
    {"weather_badge": "BAD_IFR"},
    {"weather_badge": "MVFR"},
    {"flight_category": "VFR", "vis_sm": 0.5},
    {"flight_category": "MVFR", "vis_sm": 0.932},
    {"flight_category": "IFR", "vis_sm": "0.9"},
]
WIND_CASES = [
    ({}, {}),
    ({"wind_kts": 14}, {"wind_kts": 15}),
    ({"wind_kts": 22}, None),
    ({"wind_kts": 12, "wind_gust_kts": 22}, {"wind_kts": 8}),
    ({"wind_kts": 30}, {"wind_kts": 10, "max_crosswind_kts": 18}),
    (None, {"wind_kts": 12.5, "wind_gust_kts": 19.5}),
    ({"max_crosswind_kts": 16.5}, {"wind_kts": 3}),
]
DURATIONS = list(range(0, 960, 7)) + [75, 210, 420, 1500]


@unittest.skipUnless(shutil.which("node"), "Node.js is not installed")
class PointsParityTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        script = (
            "const window = {};\n" + _js_points_block() + "\n"
            "const input = JSON.parse(require('fs').readFileSync(0, 'utf8'));\n"
            "const out = {\n"
            "  mult: SCX_ROTATION_MULTIPLIERS_JS,\n"
            "  base: input.durations.map(computeDispatchBaseLegPointsJS),\n"
            "  wxDep: input.wx.map(w => _evalWxCategoryPtsJS(w, false)),\n"
            "  wxArr: input.wx.map(w => _evalWxCategoryPtsJS(w, true)),\n"
            "  wind: input.wind.map(([d, a]) => _evalWindPtsJS(d, a)),\n"
            "};\n"
            "process.stdout.write(JSON.stringify(out));\n"
        )
        payload = json.dumps({"durations": DURATIONS, "wx": WX_CASES, "wind": WIND_CASES})
        res = subprocess.run(["node", "-e", script], input=payload, capture_output=True, text=True, timeout=60)
        if res.returncode != 0:
            raise AssertionError(res.stderr[-2000:])
        cls.js = json.loads(res.stdout)

    def test_rotation_multipliers(self):
        self.assertEqual({int(k): v for k, v in self.js["mult"].items()}, fpe.ROTATION_MULTIPLIERS)

    def test_base_leg_points(self):
        self.assertEqual(self.js["base"], [fpe.compute_base_leg_points(d) for d in DURATIONS])

    def test_weather_category_points(self):
        for i, wx in enumerate(WX_CASES):
            for key, is_arr in (("wxDep", False), ("wxArr", True)):
                pts, label = fpe._eval_wx_category_pts(wx, is_arr)
                self.assertEqual(self.js[key][i], {"pts": pts, "label": label}, f"{wx} arr={is_arr}")

    def test_wind_points(self):
        for i, (dep, arr) in enumerate(WIND_CASES):
            pts, label = fpe._eval_wind_pts(dep, arr)
            self.assertEqual(self.js["wind"][i], {"pts": pts, "label": label}, f"{dep} / {arr}")


class WidebodyListParityTest(unittest.TestCase):
    def test_js_list_matches_python(self):
        src = _read(APP_JS)
        m = re.search(r"const DISPATCH_WIDEBODY_TURNAROUND_ICAOS = new Set\(\[(.*?)\]\);", src, re.S)
        self.assertIsNotNone(m)
        js_codes = set(re.findall(r"'([A-Z0-9]+)'", m.group(1)))
        self.assertEqual(js_codes, set(aircraft_rules.WIDEBODY_TURNAROUND_ICAOS))


class InGamePanelCopiesTest(unittest.TestCase):
    def test_preview_copy_matches_package(self):
        for name in sorted(os.listdir(PANEL_SRC)):
            with open(os.path.join(PANEL_SRC, name), "rb") as a, open(os.path.join(PANEL_PREVIEW, name), "rb") as b:
                self.assertEqual(a.read(), b.read(), f"{name} differs between the panel package and web/in_game_panel")

    def test_layout_lists_every_file_with_its_size(self):
        layout = json.loads(_read(os.path.join(PANEL_PKG, "layout.json")))
        listed = {e["path"]: e["size"] for e in layout["content"]}
        for dirpath, _dirs, files in os.walk(PANEL_PKG):
            for name in files:
                rel = os.path.relpath(os.path.join(dirpath, name), PANEL_PKG).replace(os.sep, "/")
                if rel in ("layout.json", "manifest.json") and rel not in listed:
                    continue
                self.assertIn(rel, listed, f"{rel} is missing from layout.json")
                with open(os.path.join(dirpath, name), "rb") as fh:
                    raw = fh.read()
                # Windows checkouts use CRLF for text files, so accept both sizes.
                sizes = {len(raw), len(raw) + raw.count(b"\n") - raw.count(b"\r\n")}
                self.assertIn(listed[rel], sizes, f"{rel}: size in layout.json is out of date")

    def test_package_version_follows_app_version(self):
        manifest = json.loads(_read(os.path.join(PANEL_PKG, "manifest.json")))
        scanner_src = _read(os.path.join(ROOT, "scanner.py"))
        app_version = re.search(r'"PRO_(\d+\.\d+\.\d+)"', scanner_src).group(1)
        self.assertEqual(manifest["package_version"], app_version)


if __name__ == "__main__":
    unittest.main()
