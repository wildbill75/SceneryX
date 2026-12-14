"""
Logbook safety net: daily rotating backups and CSV / JSON export of %APPDATA%\\SceneryX\\logbook.db.

The whole career (flights, rotations, points, badges) lives in one SQLite file. A corrupted file or
one click too many on "Reset Pilot Logbook" used to lose months of flights. Backups use SQLite's
online backup API, so they are consistent even while the app writes (WAL mode).

No Windows-only imports: tested in tests/test_logbook_backup.py.
"""

from __future__ import annotations

import csv
import json
import os
import sqlite3
from datetime import datetime
from typing import Any, Dict, List, Optional

KEEP_DAILY_BACKUPS = 14
EXPORT_TABLES = ("flights", "rotations")


def _appdata_dir() -> str:
    appdata = os.environ.get("APPDATA") or os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(appdata, "SceneryX")


def default_db_path() -> str:
    return os.path.join(_appdata_dir(), "logbook.db")


def default_backup_dir() -> str:
    return os.path.join(_appdata_dir(), "logbook_backups")


def backup_logbook(db_path: Optional[str] = None, backup_dir: Optional[str] = None,
                   reason: str = "daily", keep: int = KEEP_DAILY_BACKUPS) -> Dict[str, Any]:
    """
    Copies the logbook to backup_dir. reason="daily" makes at most one copy per day
    (logbook_YYYY-MM-DD.db, the newest `keep` are kept); any other reason (e.g. "before-reset")
    always makes a timestamped copy that is never pruned automatically.
    """
    src = db_path or default_db_path()
    dest_dir = backup_dir or default_backup_dir()
    if not os.path.isfile(src):
        return {"status": "skipped", "reason": "no logbook yet"}
    os.makedirs(dest_dir, exist_ok=True)
    if reason == "daily":
        dest = os.path.join(dest_dir, f"logbook_{datetime.now().strftime('%Y-%m-%d')}.db")
        if os.path.isfile(dest):
            return {"status": "exists", "path": dest}
    else:
        safe = "".join(c if c.isalnum() or c in "-_" else "-" for c in reason)[:40]
        dest = os.path.join(dest_dir, f"logbook_{safe}_{datetime.now().strftime('%Y-%m-%d_%H%M%S')}.db")

    tmp = dest + ".tmp"
    src_conn = sqlite3.connect(src, timeout=10.0)
    try:
        dst_conn = sqlite3.connect(tmp)
        try:
            src_conn.backup(dst_conn)
        finally:
            dst_conn.close()
    finally:
        src_conn.close()
    os.replace(tmp, dest)

    if reason == "daily":
        dailies = sorted(f for f in os.listdir(dest_dir)
                         if f.startswith("logbook_") and f.endswith(".db") and len(f) == len("logbook_YYYY-MM-DD.db"))
        for old in dailies[:-max(1, keep)]:
            try:
                os.remove(os.path.join(dest_dir, old))
            except OSError:
                pass
    return {"status": "ok", "path": dest}


def _read_tables(db_path: str) -> Dict[str, List[Dict[str, Any]]]:
    out: Dict[str, List[Dict[str, Any]]] = {}
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=10.0)
    conn.row_factory = sqlite3.Row
    try:
        existing = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for t in EXPORT_TABLES:
            if t in existing:
                out[t] = [dict(r) for r in conn.execute(f'SELECT * FROM "{t}" ORDER BY rowid')]
    finally:
        conn.close()
    return out


def export_logbook(dest_path: str, fmt: str = "csv", db_path: Optional[str] = None) -> Dict[str, Any]:
    """
    Exports the logbook. JSON: one file with every exported table. CSV: one file per table
    (dest_path for flights, <name>_rotations.csv next to it), UTF-8 with BOM so Excel opens accents.
    """
    src = db_path or default_db_path()
    if not os.path.isfile(src):
        return {"status": "error", "message": "No logbook found yet: fly a dispatched flight first."}
    data = _read_tables(src)
    os.makedirs(os.path.dirname(os.path.abspath(dest_path)) or ".", exist_ok=True)
    fmt = (fmt or "csv").lower()
    if fmt == "json":
        payload = {"exported_at": datetime.now().isoformat(timespec="seconds"), "source": "SceneryX logbook", **data}
        with open(dest_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2, ensure_ascii=False, default=str)
        return {"status": "ok", "paths": [dest_path], "counts": {k: len(v) for k, v in data.items()}}

    paths = []
    base, ext = os.path.splitext(dest_path)
    for table, rows in data.items():
        path = dest_path if table == "flights" else f"{base}_{table}{ext or '.csv'}"
        cols: List[str] = []
        for r in rows:
            for k in r.keys():
                if k not in cols:
                    cols.append(k)
        with open(path, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=cols)
            w.writeheader()
            for r in rows:
                w.writerow(r)
        paths.append(path)
    return {"status": "ok", "paths": paths, "counts": {k: len(v) for k, v in data.items()}}
