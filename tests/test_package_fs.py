"""Regression tests for package renames and Safe Update restore: nothing the user owns is ever deleted."""

import json
import os
import tempfile
import unittest

import package_fs


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def _read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def _all_files(root):
    out = set()
    for dp, _, files in os.walk(root):
        for fn in files:
            out.add(_read(os.path.join(dp, fn)))
    return out


class SafeRenameTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        self.community = os.path.join(self.root, "Packages", "Community")
        os.makedirs(self.community)
        package_fs.JOURNAL_PATH = os.path.join(self.root, "moved_aside.jsonl")

    def tearDown(self):
        package_fs.JOURNAL_PATH = None
        self.tmp.cleanup()

    def test_existing_disabled_copy_is_kept_not_deleted(self):
        # Scenario from the review (P1-1): pkgA (new) and pkgA.disabled (old) both exist.
        _write(os.path.join(self.community, "pkgA", "new.txt"), "NEW")
        _write(os.path.join(self.community, "pkgA", "manifest.json"), "{}")
        _write(os.path.join(self.community, "pkgA.disabled", "old.txt"), "OLD")
        _write(os.path.join(self.community, "pkgA.disabled", "manifest.json"), "{}")

        package_fs.safe_rename(os.path.join(self.community, "pkgA"), os.path.join(self.community, "pkgA.disabled"))

        self.assertEqual(_read(os.path.join(self.community, "pkgA.disabled", "new.txt")), "NEW")
        self.assertFalse(os.path.exists(os.path.join(self.community, "pkgA")))
        backups = os.path.join(self.root, "Packages", package_fs.BACKUP_DIR_NAME)
        self.assertIn("OLD", _all_files(backups))
        # The kept copy can never be loaded by MSFS: its manifest is neutralized.
        kept = [dp for dp, _, files in os.walk(backups) if "old.txt" in files][0]
        self.assertFalse(os.path.exists(os.path.join(kept, "manifest.json")))
        self.assertTrue(os.path.exists(os.path.join(kept, "manifest.json.disabled")))
        # Nothing ends up inside Community besides the renamed package.
        self.assertEqual(sorted(os.listdir(self.community)), ["pkgA.disabled"])
        with open(package_fs.JOURNAL_PATH, encoding="utf-8") as f:
            entry = json.loads(f.readline())
        self.assertEqual(entry["action"], "moved_aside")

    def test_existing_file_is_renamed_aside(self):
        a = os.path.join(self.community, "pkg", "scenery", "a.bgl")
        _write(a, "ACTIVE")
        _write(a + ".disabled", "STALE")
        package_fs.safe_rename(a, a + ".disabled")
        folder = os.path.dirname(a)
        self.assertEqual(_read(a + ".disabled"), "ACTIVE")
        self.assertIn("STALE", _all_files(folder))

    def test_missing_source_returns_false(self):
        self.assertFalse(package_fs.safe_rename(os.path.join(self.community, "nope"), os.path.join(self.community, "x")))

    def test_official_onestore_backup_root_is_outside_official(self):
        p = os.path.join(self.root, "Packages", "Official", "OneStore", "asobo-airport-lfpg")
        self.assertEqual(package_fs.backup_root_for(p), os.path.join(self.root, "Packages", package_fs.BACKUP_DIR_NAME))

    @unittest.skipIf(not hasattr(os, "symlink"), "symlinks unavailable")
    def test_link_target_is_never_touched(self):
        real = os.path.join(self.root, "AddonsStore", "pkgB")
        _write(os.path.join(real, "data.txt"), "DATA")
        link = os.path.join(self.community, "pkgB.disabled")
        try:
            os.symlink(real, link, target_is_directory=True)
        except OSError:
            self.skipTest("cannot create symlink here")
        _write(os.path.join(self.community, "pkgB", "x.txt"), "X")
        package_fs.safe_rename(os.path.join(self.community, "pkgB"), link)
        self.assertEqual(_read(os.path.join(real, "data.txt")), "DATA")
        self.assertEqual(_read(os.path.join(self.community, "pkgB.disabled", "x.txt")), "X")


class SafeUpdateRestoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.pk = os.path.join(self.tmp.name, "Packages")
        self.orig = os.path.join(self.pk, "Community")
        self.bak = self.orig + "_SceneryX_SafeBackup"
        package_fs.JOURNAL_PATH = None

    def tearDown(self):
        self.tmp.cleanup()

    def test_addon_installed_while_parked_survives_restore(self):
        # P1-2: an update of an existing addon installed during parking used to be deleted.
        _write(os.path.join(self.bak, "addonX", "v.txt"), "v1")
        _write(os.path.join(self.bak, "addonY", "v.txt"), "y")
        _write(os.path.join(self.orig, "addonX", "v.txt"), "v2")
        _write(os.path.join(self.orig, "brandNew", "v.txt"), "new")

        res = package_fs.restore_parked_community(self.orig, self.bak)

        self.assertTrue(res["ok"], res)
        self.assertFalse(os.path.exists(self.bak))
        self.assertEqual(_read(os.path.join(self.orig, "addonX", "v.txt")), "v2")
        self.assertEqual(_read(os.path.join(self.orig, "addonY", "v.txt")), "y")
        self.assertEqual(_read(os.path.join(self.orig, "brandNew", "v.txt")), "new")
        self.assertIn("v1", _all_files(os.path.join(self.pk, package_fs.BACKUP_DIR_NAME)))
        self.assertEqual(len(res["kept_aside"]), 1)

    def test_empty_temporary_community_is_restored(self):
        _write(os.path.join(self.bak, "addonX", "v.txt"), "v1")
        os.makedirs(self.orig)
        res = package_fs.restore_parked_community(self.orig, self.bak)
        self.assertTrue(res["ok"])
        self.assertEqual(_read(os.path.join(self.orig, "addonX", "v.txt")), "v1")

    def test_nothing_to_restore(self):
        os.makedirs(self.orig)
        self.assertTrue(package_fs.restore_parked_community(self.orig, self.bak)["ok"])


class AtomicWriteTests(unittest.TestCase):
    """P2-4: Content.xml is replaced atomically and backed up once per run before the first change."""

    def test_backup_once_then_atomic_replace(self):
        with tempfile.TemporaryDirectory() as d:
            xml = os.path.join(d, "Microsoft.Limitless_x", "LocalCache", "Content.xml")
            _write(xml, "ORIGINAL")
            bdir = os.path.join(d, "backups")
            package_fs.write_text_atomic(xml, "V1", backup_dir=bdir, backup_label=package_fs.label_for_path(xml))
            package_fs.write_text_atomic(xml, "V2", backup_dir=bdir, backup_label=package_fs.label_for_path(xml))
            self.assertEqual(_read(xml), "V2")
            backups = os.listdir(bdir)
            self.assertEqual(len(backups), 1)
            self.assertTrue(backups[0].startswith("Microsoft-Limitless-x-LocalCache_"))
            self.assertEqual(_read(os.path.join(bdir, backups[0])), "ORIGINAL")
            self.assertFalse(os.path.exists(xml + ".sxtmp"))


class CopyNameTests(unittest.TestCase):
    """P2-1: Bakersfield, Baku or copyright are real sceneries, not copies."""

    def test_real_names_are_not_copies(self):
        for n in ("orbx-airport-kbfl-bakersfield", "fsdg-ubbb-baku", "devx-copyright-pack",
                  "ubbb-baku-gsx", "kbfl-bakersfield.disabled", "backupfield-airport"):
            self.assertFalse(package_fs.is_copy_or_backup_name(n), n)

    def test_copies_are_detected(self):
        for n in ("pkg - Copy", "pkg - Copy (2)", "pkg_backup", "pkg.bak", "pkg-copy2",
                  "pkg (copie)", "lfpg - copie (3)", "pkg-bak.disabled", "pkg_BACKUP_1"):
            self.assertTrue(package_fs.is_copy_or_backup_name(n), n)


if __name__ == "__main__":
    unittest.main()


class ReplaceOwnedDirTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.community = os.path.join(self.tmp, "Packages", "Community")
        os.makedirs(self.community)
        self.src = os.path.join(self.tmp, "src")
        os.makedirs(os.path.join(self.src, "html_ui"))
        with open(os.path.join(self.src, "manifest.json"), "w") as fh:
            fh.write('{"package_version": "2.0.3"}')
        with open(os.path.join(self.src, "html_ui", "panel.js"), "w") as fh:
            fh.write("new")

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_creates_when_missing(self):
        target = os.path.join(self.community, "sceneryx-ingame-panel")
        self.assertEqual(package_fs.replace_owned_dir(self.src, target), "created")
        self.assertTrue(os.path.isfile(os.path.join(target, "html_ui", "panel.js")))
        self.assertEqual(sorted(os.listdir(self.community)), ["sceneryx-ingame-panel"])

    def test_replace_removes_stale_files_and_leaves_nothing_in_community(self):
        target = os.path.join(self.community, "sceneryx-ingame-panel")
        os.makedirs(os.path.join(target, "html_ui"))
        with open(os.path.join(target, "html_ui", "old_only.js"), "w") as fh:
            fh.write("stale")
        with open(os.path.join(target, "html_ui", "panel.js"), "w") as fh:
            fh.write("old")
        self.assertEqual(package_fs.replace_owned_dir(self.src, target), "replaced")
        self.assertFalse(os.path.exists(os.path.join(target, "html_ui", "old_only.js")))
        with open(os.path.join(target, "html_ui", "panel.js")) as fh:
            self.assertEqual(fh.read(), "new")
        self.assertEqual(sorted(os.listdir(self.community)), ["sceneryx-ingame-panel"])
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "Packages", "SceneryX_Backups", "_staging")))
