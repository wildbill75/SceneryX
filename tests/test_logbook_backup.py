"""P2-10: the logbook is backed up daily and before a reset, and can be exported."""

import csv
import json
import os
import sqlite3
import tempfile
import unittest

import logbook_backup


class LogbookBackupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "logbook.db")
        self.bdir = os.path.join(self.tmp.name, "logbook_backups")
        conn = sqlite3.connect(self.db)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("CREATE TABLE flights (id INTEGER PRIMARY KEY, dep TEXT, arr TEXT, notes TEXT)")
        conn.execute("CREATE TABLE rotations (id INTEGER PRIMARY KEY, name TEXT)")
        conn.execute("INSERT INTO flights (dep, arr, notes) VALUES ('LFPG', 'EGLL', 'Très bien')")
        conn.execute("INSERT INTO rotations (name) VALUES ('AF rotation')")
        conn.commit()
        conn.close()

    def tearDown(self):
        self.tmp.cleanup()

    def test_daily_backup_once_per_day(self):
        r1 = logbook_backup.backup_logbook(self.db, self.bdir)
        r2 = logbook_backup.backup_logbook(self.db, self.bdir)
        self.assertEqual(r1["status"], "ok")
        self.assertEqual(r2["status"], "exists")
        conn = sqlite3.connect(r1["path"])
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM flights").fetchone()[0], 1)
        conn.close()

    def test_daily_pruning_keeps_reset_copies(self):
        os.makedirs(self.bdir)
        for d in range(1, 21):
            open(os.path.join(self.bdir, f"logbook_2026-01-{d:02d}.db"), "w").close()
        logbook_backup.backup_logbook(self.db, self.bdir, reason="before-reset")
        logbook_backup.backup_logbook(self.db, self.bdir, keep=14)
        files = os.listdir(self.bdir)
        self.assertEqual(len([f for f in files if len(f) == len("logbook_YYYY-MM-DD.db")]), 14)
        self.assertEqual(len([f for f in files if "before-reset" in f]), 1)

    def test_export_csv_and_json(self):
        out = os.path.join(self.tmp.name, "exp", "log.csv")
        res = logbook_backup.export_logbook(out, "csv", db_path=self.db)
        self.assertEqual(res["counts"], {"flights": 1, "rotations": 1})
        with open(out, encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(rows[0]["notes"], "Très bien")
        self.assertTrue(os.path.isfile(os.path.join(self.tmp.name, "exp", "log_rotations.csv")))
        outj = os.path.join(self.tmp.name, "log.json")
        logbook_backup.export_logbook(outj, "json", db_path=self.db)
        with open(outj, encoding="utf-8") as f:
            self.assertEqual(json.load(f)["flights"][0]["arr"], "EGLL")

    def test_missing_logbook(self):
        self.assertEqual(logbook_backup.backup_logbook(os.path.join(self.tmp.name, "none.db"), self.bdir)["status"], "skipped")


if __name__ == "__main__":
    unittest.main()
