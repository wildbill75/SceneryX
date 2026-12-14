"""The build must leave a version.json that the installed app accepts (P1-4)."""

import json
import os
import tempfile
import unittest

import release_manifest
import updater_security

SHA = "ab" * 32
REPO_VERSION_JSON = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "version.json")


class ReleaseManifestTests(unittest.TestCase):
    def _repo_manifest(self):
        with open(REPO_VERSION_JSON, encoding="utf-8") as f:
            return json.load(f)

    def test_pro_build_produces_manifest_accepted_by_updater(self):
        cfg = release_manifest.build_release_fields(self._repo_manifest(), "PRO_2.0.4", SHA, "2026-12-20")
        rel = updater_security.select_release(cfg, release_manifest._normalize)
        self.assertEqual(rel["version"], "PRO_2.0.4")
        self.assertEqual(rel["sha256"], SHA)
        self.assertTrue(rel["download_url"].endswith("/patches/PRO_2.0.4/SceneryX_PRO_2.0.4_Setup.exe"))
        self.assertEqual(cfg["installer_filename"], "SceneryX_PRO_2.0.4_Setup.exe")
        self.assertEqual(cfg["latest_version"], cfg["version"])

    def test_lite_build_leaves_pro_channel_untouched(self):
        before = self._repo_manifest()
        cfg = release_manifest.build_release_fields(before, "LITE_2.0.4", SHA)
        for k in ("version", "latest_version", "sha256", "download_url", "installer_filename"):
            self.assertEqual(cfg.get(k), before.get(k))
        self.assertEqual(cfg["lite_version"], "LITE_2.0.4")
        self.assertEqual(cfg["lite_sha256"], SHA)

    def test_bad_inputs_are_refused(self):
        with self.assertRaises(ValueError):
            release_manifest.build_release_fields({}, "PRO_2.0.4", "not-a-hash")
        with self.assertRaises(ValueError):
            release_manifest.build_release_fields({}, "nightly", SHA)

    def test_write_is_atomic_and_validated(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "version.json")
            with open(p, "w", encoding="utf-8") as f:
                json.dump(self._repo_manifest(), f)
            cfg = release_manifest.write_release_manifest(p, "PRO_2.0.4", SHA)
            with open(p, encoding="utf-8") as f:
                self.assertEqual(json.load(f), cfg)
            self.assertFalse(os.path.exists(p + ".tmp"))

    def test_rc_tags_are_normalized(self):
        cfg = release_manifest.build_release_fields({}, "RC_v2.1.0", SHA)
        self.assertEqual(cfg["version"], "PRO_2.1.0")


if __name__ == "__main__":
    unittest.main()
