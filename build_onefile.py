import os
import subprocess

BASE_DIR = r"D:\SceneryX"
ICON_PATH = os.path.join(BASE_DIR, "icon.ico")

print("Building single-file SceneryX.exe in D:\\SceneryX with custom icon...")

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
    f"--add-data={os.path.join(BASE_DIR, 'installed_airports.json')};.",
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
