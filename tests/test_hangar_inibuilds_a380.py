"""The iniBuilds A380 and its livery packages show as one aircraft with its liveries.

Layout copied from a real install (MSFS 2024 Store, Dec 2026): the aircraft package
inibuilds-aircraft-a380 and one package per livery (inibuilds-aircraft-a380-800-uae-edf, ...), each
declared content_type AIRCRAFT but holding only
SimObjects/Airplanes/inibuilds-a380/liveries/inibuilds/<name>/livery.cfg, whose only data is
name="[EA] Emirates A6-EDF". The scanner used to turn every livery package into its own aircraft
with 0 liveries.
"""
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import hangar_scanner as hs  # noqa: E402

LIVERY_PACKAGES = (
    ("inibuilds-aircraft-a380-800-uae-edf", "Airbus A380-800 Emirates A6-EDF", "emirates a6-edf", "[EA] Emirates A6-EDF"),
    ("inibuilds-aircraft-a380-800-uae-evm", "Airbus A380-800 Emirates Old A6-EVM", "emirates old a6-evm", "[EA] Emirates Old A6-EVM"),
    ("inibuilds-aircraft-a380-800-sia-skz", "Airbus A380-800 Singapore 9V-SKZ", "singapore airlines 9v-skz", "[RR] Singapore Airlines 9V-SKZ"),
)


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def _package(root, name, title, rel_files):
    pkg = os.path.join(root, name)
    _write(os.path.join(pkg, "manifest.json"), json.dumps({
        "content_type": "AIRCRAFT", "title": title, "manufacturer": "Airbus", "creator": "iniBuilds",
        "package_version": "0.0.14",
    }))
    for rel, text in rel_files.items():
        _write(os.path.join(pkg, *rel.split("/")), text)
    _write(os.path.join(pkg, "layout.json"), json.dumps({"content": [
        {"path": p, "size": len(t), "date": 0} for p, t in rel_files.items()
    ]}))


def _build_community(root):
    ac = "SimObjects/Airplanes/inibuilds-a380"
    _package(root, "inibuilds-aircraft-a380", "iniBuilds A380", {
        f"{ac}/common/config/aircraft.cfg": (
            '[GENERAL]\natc_type = "Airbus"\nicao_manufacturer ="AIRBUS"\nicao_model ="A380"\n'
            'icao_type_designator = A388\n[FLTSIM.0]\nTitle="Airbus A380"\nui_manufacturer="Airbus"\n'
            'ui_type="A380"\nui_variation="A380"\nui_createdby="iniBuilds"\natc_id=""\nicao_airline=""\n'
            'isUserSelectable=1\nisFlyable=1\n'
        ),
        f"{ac}/presets/inibuilds/a380-800_rr/config/aircraft.cfg": (
            '[GENERAL]\nicao_type_designator = "A388"\natc_model = "A380-800"\n[FLTSIM.0]\n'
            'title = "A380-800 RR Cabin"\nui_type="A380-800"\nui_variation="A380-800 RR Cabin"\n'
            'ui_powerplant_specifics="RR"\nui_createdby="iniBuilds"\n'
        ),
        f"{ac}/liveries/inibuilds/inibuilds/livery.cfg": '[Selection]\nrequired_tags = "A388_fuselage"\n[General]\nname="iniBuilds"\n',
        f"{ac}/liveries/inibuilds/white/livery.cfg": '[Selection]\nrequired_tags = "A388_fuselage"\n[General]\nname="White"\n',
    })
    for name, title, folder, livery_name in LIVERY_PACKAGES:
        base = f"{ac}/liveries/inibuilds/{folder}"
        _package(root, name, title, {
            f"{base}/livery.cfg": f'[Version]\nmajor = 1\nminor = 0\n[Selection]\nrequired_tags = "A388_exterior"\n[General]\nname="{livery_name}"\n',
            f"{base}/model.a388_belly/livery.xml": "<ModelInfo/>",
            f"{base}/model.a388_belly/a388_belly_lod00.gltf": "{}",
        })


class InibuildsA380Hangar(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="scx_hangar_a380_")
        community = os.path.join(cls.tmp, "Community")
        _build_community(community)
        with mock.patch.object(hs, "HANGAR_CACHE_JSON_PATH", os.path.join(cls.tmp, "hangar_cache.json")), \
                mock.patch.object(hs, "get_settings", lambda: {}), \
                mock.patch.object(hs, "save_settings", lambda *a, **k: None):
            cls.state = hs.scan_hangar_packages(custom_scan_paths=[community])

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _a388(self):
        return [a for a in self.state["aircraft"] if str(a.get("icao_type") or "").upper() == "A388"]

    def test_one_aircraft_only(self):
        a388 = self._a388()
        self.assertEqual([a["id"] for a in a388], ["inibuilds_a380"], [a.get("name") for a in a388])
        self.assertEqual(a388[0]["name"], "iniBuilds A380")

    def test_livery_packages_are_its_liveries(self):
        livs = self._a388()[0]["liveries"]
        regs = sorted(lv["registration"] for lv in livs)
        self.assertEqual(regs, ["9V-SKZ", "A6-EDF", "A6-EVM"])
        by_reg = {lv["registration"]: lv for lv in livs}
        self.assertEqual(by_reg["A6-EDF"]["airline_icao"], "UAE")
        self.assertEqual(by_reg["9V-SKZ"]["airline_icao"], "SIA")
        self.assertEqual(by_reg["A6-EDF"]["engine_variant"], "EA")
        self.assertEqual(by_reg["9V-SKZ"]["engine_variant"], "RR")


if __name__ == "__main__":
    unittest.main()
