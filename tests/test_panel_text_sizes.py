"""The in-game panel 150% text size (used in VR) stays in step with the panel CSS."""
import json
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import build_panel_text_sizes as sizes  # noqa: E402

PANEL = os.path.join(ROOT, "sceneryx-ingame-panel", "html_ui", "InGamePanels", "SceneryX_Remote")


def _read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read().replace("\r\n", "\n")


class PanelTextSizesTest(unittest.TestCase):
    def test_generated_size_files_are_up_to_date(self):
        for path, text in sizes.expected_files().items():
            self.assertTrue(os.path.exists(path), f"missing {os.path.basename(path)}: run tools/build_panel_text_sizes.py")
            self.assertEqual(_read(path), text, f"{os.path.basename(path)} is stale: run tools/build_panel_text_sizes.py")

    def test_js_offers_exactly_the_generated_sizes(self):
        js = _read(os.path.join(PANEL, "SceneryX_Remote.js"))
        m = re.search(r"const SCX_TEXT_SIZES = \[([^\]]*)\]", js)
        self.assertIsNotNone(m)
        offered = [int(x) for x in m.group(1).split(",")]
        self.assertEqual(offered, [100] + list(sizes.SIZES))

    def test_size_files_are_in_the_package_layout(self):
        with open(os.path.join(ROOT, "sceneryx-ingame-panel", "layout.json"), encoding="utf-8") as fh:
            listed = {e["path"] for e in json.load(fh)["content"]}
        for p in sizes.SIZES:
            self.assertIn(f"html_ui/InGamePanels/SceneryX_Remote/SceneryX_Remote.size{p}.css", listed)

    def test_text_grows_and_borders_do_not(self):
        css = sizes.build(130, "a { font-size: 10px; border: 1px solid #fff; padding: 4px 8px !important; width: 50%; }")
        self.assertIn("font-size: 13px;", css)
        self.assertIn("padding: 5.2px 10.4px !important;", css)
        self.assertIn("width: 50%;", css)
        self.assertNotIn("border", css)

    def test_no_css_gap_in_panel_styles(self):
        for name in os.listdir(PANEL):
            if name.endswith(".css"):
                self.assertIsNone(re.search(r"(^|[;{\s])(row-|column-)?gap\s*:", _read(os.path.join(PANEL, name))),
                                  f"CSS gap found in {name} (not supported by the in-game panel)")


if __name__ == "__main__":
    unittest.main()
