"""Keep the in-game panel copies in step after editing the panel.

Single source: sceneryx-ingame-panel/html_ui/InGamePanels/SceneryX_Remote/
(SceneryX_Remote.html / .css / .js). This script:
  1. copies the three files to web/in_game_panel/ (desktop preview; index.html there is not touched),
  2. sets manifest.json "package_version" to the app version from scanner.py,
  3. rewrites the size and date of every file in layout.json (files that did not change keep their date).

Run it from the repository root on Windows, where files have their final line endings:
    python tools/sync_ingame_panel.py
tests/test_shared_rules_parity.py fails when one of these steps was forgotten.
"""
import json
import os
import re
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PKG = os.path.join(ROOT, "sceneryx-ingame-panel")
SRC = os.path.join(PKG, "html_ui", "InGamePanels", "SceneryX_Remote")
PREVIEW = os.path.join(ROOT, "web", "in_game_panel")
FILETIME_EPOCH_OFFSET = 11644473600  # seconds between 1601-01-01 and 1970-01-01


def app_version():
    with open(os.path.join(ROOT, "scanner.py"), encoding="utf-8") as fh:
        return re.search(r'"PRO_(\d+\.\d+\.\d+)"', fh.read()).group(1)


def sync_preview():
    for name in sorted(os.listdir(SRC)):
        shutil.copyfile(os.path.join(SRC, name), os.path.join(PREVIEW, name))
        print(f"  copied {name} -> web/in_game_panel/")


def sync_manifest_version():
    path = os.path.join(PKG, "manifest.json")
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    version = app_version()
    new = re.sub(r'("package_version"\s*:\s*")[^"]*(")', rf"\g<1>{version}\g<2>", text, count=1)
    if new != text:
        with open(path, "w", encoding="utf-8", newline="") as fh:
            fh.write(new)
        print(f"  manifest.json package_version -> {version}")


def rewrite_layout():
    path = os.path.join(PKG, "layout.json")
    with open(path, encoding="utf-8") as fh:
        old = {e["path"]: e for e in json.load(fh).get("content", [])}
    entries = []
    for dirpath, _dirs, files in os.walk(PKG):
        for name in sorted(files):
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, PKG).replace(os.sep, "/")
            if rel == "layout.json":
                continue
            size = os.path.getsize(full)
            prev = old.get(rel)
            if prev and prev.get("size") == size:
                date = prev["date"]
            else:
                date = int((os.path.getmtime(full) + FILETIME_EPOCH_OFFSET) * 10**7)
            entries.append({"path": rel, "size": size, "date": date})
    order = list(old)
    entries.sort(key=lambda e: (order.index(e["path"]) if e["path"] in order else len(order), e["path"]))
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(json.dumps({"content": entries}, indent=2))
    print(f"  layout.json: {len(entries)} files")


def main():
    sync_preview()
    sync_manifest_version()
    rewrite_layout()
    return 0


if __name__ == "__main__":
    sys.exit(main())
