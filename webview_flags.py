"""Chromium flags for the SceneryX window (WebView2).

The window used to force the dedicated GPU (--force-high-performance-gpu). On
laptops and on desktops with an integrated GPU that pulls the WebView onto the
same graphics card as MSFS, so the map competes with the simulator for GPU time
and VRAM. Windows now picks the GPU itself, unless the user opts back in with
"webview_high_performance_gpu": true in %APPDATA%\\SceneryX\\settings.json.
"""
import json
import os

BASE_ARGS = (
    "--ignore-gpu-blocklist",
    "--enable-gpu-rasterization",
    "--enable-zero-copy",
    "--enable-accelerated-2d-canvas",
    "--enable-oop-rasterization",
    "--num-raster-threads=4",
)
HIGH_PERF_GPU_ARG = "--force-high-performance-gpu"
SETTING_KEY = "webview_high_performance_gpu"


def _settings_path():
    appdata = os.environ.get("APPDATA") or os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(appdata, "SceneryX", "settings.json")


def _wants_high_performance_gpu(settings=None):
    if settings is None:
        settings = {}
        path = _settings_path()
        for candidate in (path, path + ".bak"):
            try:
                with open(candidate, "r", encoding="utf-8") as fh:
                    data = json.load(fh)
                if isinstance(data, dict):
                    settings = data
                    break
            except Exception:
                continue
    return settings.get(SETTING_KEY) is True


def browser_args(settings=None):
    args = list(BASE_ARGS)
    if _wants_high_performance_gpu(settings):
        args.insert(-1, HIGH_PERF_GPU_ARG)
    return " ".join(args)


def apply(environ=None):
    """Sets WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS unless something already set it."""
    environ = os.environ if environ is None else environ
    environ.setdefault("WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS", browser_args())
    return environ["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"]
