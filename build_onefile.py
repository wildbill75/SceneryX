import os
import subprocess
import tempfile

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ICON_PATH = os.path.join(BASE_DIR, "icon.ico")

print(f"Building single-file SceneryX.exe in {BASE_DIR} with custom icon...")

# Never bundle the developer's own scan result (installed sceneries, local paths): ship an empty list.
_NEUTRAL_DIR = tempfile.mkdtemp(prefix="scx_neutral_")
NEUTRAL_INSTALLED_AIRPORTS = os.path.join(_NEUTRAL_DIR, "installed_airports.json")
with open(NEUTRAL_INSTALLED_AIRPORTS, "w", encoding="utf-8") as _f:
    _f.write("[]")

pyinstaller_cmd = [
    "pyinstaller",
    "--noconfirm",
    "--onefile",
    "--windowed",
    "--name=SceneryX",
    f"--icon={ICON_PATH}",
    f"--distpath={BASE_DIR}",
    f"--add-data={os.path.join(BASE_DIR, 'airports.json')};.",
    f"--add-data={os.path.join(BASE_DIR, 'airlines_2026.json')};.",
    f"--add-data={os.path.join(BASE_DIR, 'airport_airlines.json')};.",
    f"--add-data={os.path.join(BASE_DIR, 'airport_routes.json')};.",
    f"--add-data={os.path.join(BASE_DIR, 'airport_runways.json')};.",
    f"--add-data={os.path.join(BASE_DIR, 'airport_runway_thresholds.json')};.",
    f"--add-data={NEUTRAL_INSTALLED_AIRPORTS};.",
    f"--add-data={ICON_PATH};.",
    f"--add-data={os.path.join(BASE_DIR, 'web')};web",
    f"--add-data={os.path.join(BASE_DIR, 'legal')};legal",
    f"--add-data={os.path.join(BASE_DIR, 'sceneryx-ingame-panel')};sceneryx-ingame-panel",
    "--collect-all=SimConnect",
    "--collect-all=pystray",
    "--collect-all=PIL",
    "--hidden-import=logbook_db",
    "--hidden-import=msfs_lifecycle",
    "--hidden-import=sqlite3",
    os.path.join(BASE_DIR, "main.py")
]

res = subprocess.run(pyinstaller_cmd, cwd=BASE_DIR)

if res.returncode == 0:
    print("Single-file build successful!")
    print(f"Executable created at: {os.path.join(BASE_DIR, 'SceneryX.exe')}")
else:
    print(f"Build failed with code {res.returncode}")
