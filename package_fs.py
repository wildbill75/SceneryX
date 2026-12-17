"""
SceneryX package file-system helpers (no Windows-only imports, unit-testable anywhere).

Rule enforced here: SceneryX never deletes a user's scenery package to make room for a rename.
When a rename target already exists, the existing item is *moved aside* (kept on disk) instead:

* a folder is moved to a ``SceneryX_Backups\\<timestamp>`` folder next to the Community folder
  (same drive, so the move is instant), and its manifest.json / layout.json are renamed to
  ``.disabled`` so MSFS can never load it as a second copy of the package;
* a file is renamed in place to ``<name>.sxold-<timestamp>``.

Every move-aside is appended to a journal (``moved_aside.jsonl`` in %APPDATA%\\SceneryX) so the
user (or support) can find the kept copy again.
"""

from __future__ import annotations

import json
import os
import re
import stat
import threading
from datetime import datetime
from typing import Optional

BACKUP_DIR_NAME = "SceneryX_Backups"
FILE_SUFFIX_PREFIX = ".sxold-"

# Set by main.py at startup; None disables journaling (tests).
JOURNAL_PATH: Optional[str] = None
_JOURNAL_LOCK = threading.Lock()

# MSFS containers whose parent must not receive our backup folder (Official\OneStore, Official\Steam).
_NESTED_OFFICIAL_DIRS = {"onestore", "steam"}


# A copy / backup marker only at the END of a name: "pkg - Copy", "pkg - Copy (2)", "pkg_backup",
# "pkg.bak", "pkg-copy2", "pkg (copie)". Words that merely start with those letters (bakersfield,
# baku, copyright) are NOT copies.
_COPY_SUFFIX_RE = re.compile(r"[-_\s.(]+(?:copy|copie|backup|bak)[\s_-]*\(?\d*\)?$", re.IGNORECASE)


def is_copy_or_backup_name(name: str) -> bool:
    """True if a package / profile name (without .disabled or file extension) ends with a copy marker."""
    n = str(name or "").strip()
    if n.lower().endswith(".disabled"):
        n = n[:-9]
    return bool(_COPY_SUFFIX_RE.search(n))


def _stamp() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S")


def is_link_or_junction(p: str) -> bool:
    """True for a symlink or an NTFS junction (both are pointers: removing them never touches the target)."""
    if not p:
        return False
    try:
        if os.path.islink(p):
            return True
        isjunction = getattr(os.path, "isjunction", None)
        if isjunction is not None and isjunction(p):
            return True
        st = os.lstat(p)
        attrs = getattr(st, "st_file_attributes", 0)
        reparse = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
        return bool(attrs & reparse)
    except OSError:
        return False


def path_exists_any(p: str) -> bool:
    """True if anything sits at p, including a broken symlink or junction."""
    if not p:
        return False
    return os.path.exists(p) or is_link_or_junction(p)


def _unique(path: str) -> str:
    if not path_exists_any(path):
        return path
    i = 2
    while path_exists_any(f"{path}-{i}"):
        i += 1
    return f"{path}-{i}"


def backup_root_for(item_path: str) -> str:
    """
    Folder that receives moved-aside packages: a ``SceneryX_Backups`` sibling of the folder that
    contains the package (for ...\\Packages\\Community\\pkg -> ...\\Packages\\SceneryX_Backups).
    Never inside Community itself, so MSFS does not scan it.
    """
    container = os.path.dirname(os.path.abspath(item_path))
    if os.path.basename(container).lower() in _NESTED_OFFICIAL_DIRS:
        container = os.path.dirname(container)
    parent = os.path.dirname(container) or container
    return os.path.join(parent, BACKUP_DIR_NAME)


def neutralize_package_manifests(folder: str) -> None:
    """Renames manifest.json / layout.json to .disabled so MSFS ignores the folder."""
    for mf in ("manifest.json", "layout.json"):
        src = os.path.join(folder, mf)
        dst = os.path.join(folder, mf + ".disabled")
        if os.path.isfile(src):
            if path_exists_any(dst):
                os.rename(dst, _unique(dst + FILE_SUFFIX_PREFIX + _stamp()))
            os.rename(src, dst)


def _journal(entry: dict) -> None:
    path = JOURNAL_PATH
    if not path:
        return
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with _JOURNAL_LOCK:
            with open(path, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception as e:
        print(f"[package_fs] Could not write move-aside journal: {e}")


def move_aside(path: str, reason: str = "") -> Optional[str]:
    """
    Moves an existing file or folder out of the way WITHOUT deleting it. Returns the new location,
    or None if nothing was at ``path``. A link / junction is only a pointer, so it is simply removed
    (its target is untouched). Raises OSError if the move fails: the caller must then abort.
    """
    if not path_exists_any(path):
        return None
    if is_link_or_junction(path):
        if os.path.isdir(path) and not os.path.islink(path):
            os.rmdir(path)  # junction: rmdir removes the pointer only
        else:
            os.unlink(path)
        _journal({"at": datetime.now().isoformat(timespec="seconds"), "action": "unlinked_pointer",
                  "path": path, "reason": reason})
        return None

    if os.path.isdir(path):
        root = os.path.join(backup_root_for(path), _stamp())
        os.makedirs(root, exist_ok=True)
        target = _unique(os.path.join(root, os.path.basename(path)))
        os.rename(path, target)
        try:
            neutralize_package_manifests(target)
        except OSError as e:
            print(f"[package_fs] Could not neutralize manifests in {target}: {e}")
    else:
        target = _unique(path + FILE_SUFFIX_PREFIX + _stamp())
        os.rename(path, target)

    print(f"[package_fs] Kept existing copy: {path} -> {target} ({reason})")
    _journal({"at": datetime.now().isoformat(timespec="seconds"), "action": "moved_aside",
              "from": path, "to": target, "reason": reason})
    return target


def safe_rename(src: str, dst: str, reason: str = "rename target already existed") -> bool:
    """
    Renames src to dst. If dst already exists it is moved aside first (never deleted).
    Returns False if src does not exist. Raises OSError if the rename itself fails.
    """
    if not src or not path_exists_any(src):
        return False
    if os.path.abspath(src).lower() == os.path.abspath(dst).lower():
        return True
    if path_exists_any(dst):
        move_aside(dst, reason=reason)
    os.rename(src, dst)
    return True


_BACKED_UP_THIS_RUN = set()
_BACKUP_LOCK = threading.Lock()
MAX_FILE_BACKUPS = 10


def label_for_path(path: str) -> str:
    """Short file-name-safe label from the two parent folders (tells MSFS 2020 and 2024 Content.xml apart)."""
    parent = os.path.dirname(os.path.abspath(path))
    parts = [os.path.basename(os.path.dirname(parent)), os.path.basename(parent)]
    return re.sub(r"[^A-Za-z0-9]+", "-", "-".join(p for p in parts if p)).strip("-")[:60] or "file"


def write_text_atomic(path: str, text: str, backup_dir: Optional[str] = None, backup_label: str = "") -> None:
    """
    Writes `text` to `path` through a temporary file + os.replace, so a crash or power cut never
    leaves a truncated file. If `backup_dir` is given, the current file is copied there once per
    run before the first change (``<label>_<timestamp>_<name>``), keeping the newest MAX_FILE_BACKUPS.
    """
    import shutil
    if backup_dir and os.path.isfile(path):
        key = os.path.normcase(os.path.abspath(path))
        with _BACKUP_LOCK:
            first = key not in _BACKED_UP_THIS_RUN
            _BACKED_UP_THIS_RUN.add(key)
        if first:
            try:
                os.makedirs(backup_dir, exist_ok=True)
                prefix = f"{backup_label or 'file'}_"
                dest = os.path.join(backup_dir, f"{prefix}{_stamp()}_{os.path.basename(path)}")
                shutil.copy2(path, _unique(dest))
                olds = sorted(f for f in os.listdir(backup_dir) if f.startswith(prefix))
                for f in olds[:-MAX_FILE_BACKUPS]:
                    try:
                        os.remove(os.path.join(backup_dir, f))
                    except OSError:
                        pass
            except Exception as e:
                print(f"[package_fs] Backup of {path} failed: {e}")
    tmp = f"{path}.sxtmp"
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def restore_parked_community(original: str, backup: str) -> dict:
    """
    Safe Update Mode restore for one Community folder.

    ``backup`` is the parked Community (renamed away before the MSFS update) and ``original`` is the
    Community MSFS saw while parked, which may contain addons installed meanwhile. Steps:

    1. every item installed in ``original`` while parked is moved into ``backup``. If an item with
       the same name is already parked, the newly installed one wins (it is the user's latest
       install / update) and the parked older copy is moved aside, never deleted;
    2. ``original`` is removed only if it is now empty;
    3. ``backup`` is renamed back to ``original``.

    Returns {"ok": bool, "moved": [...], "kept_aside": [...], "left_in_place": [...], "error": str}.
    Nothing is deleted: on any failure the function stops and reports what is left where.
    """
    result = {"ok": False, "moved": [], "kept_aside": [], "left_in_place": [], "error": ""}
    if not os.path.isdir(backup):
        result["ok"] = True
        return result

    if path_exists_any(original):
        if not os.path.isdir(original) or is_link_or_junction(original):
            result["error"] = f"{original} is not a regular folder; restore it by hand."
            return result
        for name in sorted(os.listdir(original)):
            src = os.path.join(original, name)
            dest = os.path.join(backup, name)
            try:
                if path_exists_any(dest):
                    kept = move_aside(dest, reason="Safe Update restore: newer copy installed while parked")
                    if kept:
                        result["kept_aside"].append(kept)
                os.rename(src, dest)
                result["moved"].append(name)
            except OSError as e:
                result["left_in_place"].append(name)
                result["error"] = f"Could not move {name}: {e}"
        if result["left_in_place"]:
            return result
        try:
            os.rmdir(original)
        except OSError as e:
            result["error"] = f"Could not remove the temporary Community folder: {e}"
            return result

    try:
        os.rename(backup, original)
    except OSError as e:
        result["error"] = f"Could not rename the parked folder back: {e}"
        return result
    result["ok"] = True
    return result


def replace_owned_dir(src: str, target: str) -> str:
    """Install a fresh copy of `src` at `target`, a folder that belongs to SceneryX itself
    (the in-game panel package), without leaving files from an older version behind.

    The copy is built in SceneryX_Backups/_staging (same drive, outside Community, so MSFS
    never scans it), then swapped in with two renames: MSFS never sees a half-copied package. Returns "replaced", "created" or, when the swap is not
    possible (target is a link/junction, or files are locked while MSFS runs), "merged"
    after copying over the existing folder as older versions did.
    """
    import shutil

    if is_link_or_junction(target):
        shutil.copytree(src, target, dirs_exist_ok=True)
        return "merged"
    base = os.path.basename(os.path.normpath(target))
    work = os.path.join(backup_root_for(target), "_staging")
    os.makedirs(work, exist_ok=True)
    staging = _unique(os.path.join(work, f"{base}.new-{_stamp()}"))
    shutil.copytree(src, staging)
    if not os.path.exists(target):
        os.rename(staging, target)
        return "created"
    old = _unique(os.path.join(work, f"{base}.old-{_stamp()}"))
    try:
        os.rename(target, old)
    except OSError:
        shutil.rmtree(staging, ignore_errors=True)
        shutil.copytree(src, target, dirs_exist_ok=True)
        return "merged"
    try:
        os.rename(staging, target)
    except OSError:
        os.rename(old, target)
        shutil.rmtree(staging, ignore_errors=True)
        shutil.copytree(src, target, dirs_exist_ok=True)
        return "merged"
    shutil.rmtree(old, ignore_errors=True)
    try:
        os.rmdir(work)
    except OSError:
        pass
    return "replaced"
