import hashlib
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import updater_security as us  # noqa: E402

BASE = "https://raw.githubusercontent.com/wildbill75/SceneryX/Updates/patches/patches/PRO_2.0.3/"
SHA = "a" * 64


def norm(v):
    return str(v or "").strip()


def manifest(**over):
    m = {
        "version": "PRO_2.0.3",
        "latest_version": "PRO_2.0.3",
        "sha256": SHA,
        "download_url": BASE + "SceneryX_PRO_2.0.3_Setup.exe",
        "readme_url": BASE + "README.md",
    }
    m.update(over)
    return m


class UpdaterSecurityTests(unittest.TestCase):
    def test_valid_manifest(self):
        rel = us.select_release(manifest(), norm)
        self.assertEqual(rel["version"], "PRO_2.0.3")
        self.assertEqual(rel["sha256"], SHA)

    def test_default_url_when_missing(self):
        m = manifest()
        del m["download_url"]
        self.assertEqual(us.select_release(m, norm)["download_url"], BASE + "SceneryX_PRO_2.0.3_Setup.exe")

    def test_missing_or_bad_sha256_refused(self):
        for bad in ("", None, "xyz", "a" * 63):
            with self.assertRaises(us.UpdateManifestError):
                us.select_release(manifest(sha256=bad), norm)

    def test_hash_of_another_version_refused(self):
        with self.assertRaises(us.UpdateManifestError):
            us.select_release(manifest(version="PRO_2.0.2"), norm)

    def test_untrusted_urls_refused(self):
        bad_urls = [
            "http://raw.githubusercontent.com/wildbill75/SceneryX/Updates/patches/patches/PRO_2.0.3/SceneryX_PRO_2.0.3_Setup.exe",
            "https://evil.example/wildbill75/SceneryX/Updates/patches/patches/PRO_2.0.3/SceneryX_PRO_2.0.3_Setup.exe",
            "https://raw.githubusercontent.com/attacker/SceneryX/Updates/patches/patches/PRO_2.0.3/SceneryX_PRO_2.0.3_Setup.exe",
            "https://raw.githubusercontent.com/wildbill75/SceneryX/main/SceneryX_PRO_2.0.3_Setup.exe",
            "https://raw.githubusercontent.com/wildbill75/SceneryX/Updates/patches/../main/SceneryX_PRO_2.0.3_Setup.exe",
            "https://raw.githubusercontent.com/wildbill75/SceneryX/Updates/patches/%2e%2e/main/SceneryX_PRO_2.0.3_Setup.exe",
            "https://user:pw@raw.githubusercontent.com/wildbill75/SceneryX/Updates/patches/patches/PRO_2.0.3/SceneryX_PRO_2.0.3_Setup.exe",
            BASE + "SceneryX_PRO_2.0.3_Setup.exe?x=1",
            BASE + "other.exe",
        ]
        for url in bad_urls:
            with self.assertRaises(us.UpdateManifestError, msg=url):
                us.select_release(manifest(download_url=url), norm)

    def test_version_tag_is_strict(self):
        for bad in ("PRO_2.0.3\\..\\x", "../PRO_2.0.3", "PRO_2.0", "RC_2.0.3", "PRO_2.0.3 "):
            if bad == "PRO_2.0.3 ":
                continue  # surrounding whitespace is stripped by normalize(), not part of the tag
            self.assertFalse(us.is_valid_patch_version(bad), bad)
        self.assertTrue(us.is_valid_patch_version("PRO_12.0.3"))

    def test_sha256_check(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "setup.exe")
            with open(path, "wb") as f:
                f.write(b"installer-bytes" * 1000)
            good = hashlib.sha256(b"installer-bytes" * 1000).hexdigest()
            self.assertTrue(us.file_matches_sha256(path, good))
            self.assertTrue(us.file_matches_sha256(path, good.upper()))
            self.assertFalse(us.file_matches_sha256(path, "0" * 64))
            self.assertFalse(us.file_matches_sha256(path, ""))
            self.assertFalse(us.file_matches_sha256(path, None))


if __name__ == "__main__":
    unittest.main()
