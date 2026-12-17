"""
NVIDIA GPU telemetry through NVML (nvml.dll, shipped with every NVIDIA driver), read in-process.

Replaces launching nvidia-smi.exe every 1.2 s during flights (a new process each time, a CPU cost
taken from MSFS). Pure ctypes, no extra dependency. Returns None when NVML is not available
(AMD / Intel GPU, old driver), and the caller falls back to its previous method.
"""

from __future__ import annotations

import ctypes
import os
import threading
from typing import Any, Dict, Optional

_LOCK = threading.Lock()
_LIB = None
_HANDLE = None
_FAILED = False

NVML_TEMPERATURE_GPU = 0
NVML_CLOCK_GRAPHICS = 0


class _Memory(ctypes.Structure):
    _fields_ = [("total", ctypes.c_ulonglong), ("free", ctypes.c_ulonglong), ("used", ctypes.c_ulonglong)]


class _Utilization(ctypes.Structure):
    _fields_ = [("gpu", ctypes.c_uint), ("memory", ctypes.c_uint)]


def _load_library():
    candidates = []
    if os.name == "nt":
        sysroot = os.environ.get("SystemRoot", r"C:\Windows")
        candidates = [
            os.path.join(sysroot, "System32", "nvml.dll"),
            os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "NVIDIA Corporation", "NVSMI", "nvml.dll"),
            "nvml.dll",
        ]
        loader = getattr(ctypes, "WinDLL", ctypes.CDLL)
    else:
        candidates = ["libnvidia-ml.so.1"]
        loader = ctypes.CDLL
    for c in candidates:
        try:
            return loader(c)
        except OSError:
            continue
    return None


def _init() -> bool:
    global _LIB, _HANDLE, _FAILED
    if _HANDLE is not None:
        return True
    if _FAILED:
        return False
    lib = _load_library()
    if lib is None:
        _FAILED = True
        return False
    try:
        if lib.nvmlInit_v2() != 0:
            _FAILED = True
            return False
        handle = ctypes.c_void_p()
        if lib.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(handle)) != 0:
            _FAILED = True
            return False
        _LIB, _HANDLE = lib, handle
        return True
    except Exception:
        _FAILED = True
        return False


def read_gpu_telemetry() -> Optional[Dict[str, Any]]:
    """Same keys as flight_perf_tracker.get_nvidia_gpu_telemetry(), or None if NVML is unavailable."""
    with _LOCK:
        if not _init():
            return None
        lib, h = _LIB, _HANDLE
        try:
            mem = _Memory()
            if lib.nvmlDeviceGetMemoryInfo(h, ctypes.byref(mem)) != 0:
                return None
            util = _Utilization()
            lib.nvmlDeviceGetUtilizationRates(h, ctypes.byref(util))
            temp = ctypes.c_uint(0)
            lib.nvmlDeviceGetTemperature(h, NVML_TEMPERATURE_GPU, ctypes.byref(temp))
            power_mw = ctypes.c_uint(0)
            lib.nvmlDeviceGetPowerUsage(h, ctypes.byref(power_mw))
            clock = ctypes.c_uint(0)
            lib.nvmlDeviceGetClockInfo(h, NVML_CLOCK_GRAPHICS, ctypes.byref(clock))
        except Exception:
            return None
    used_mb = int(mem.used // (1024 * 1024))
    total_mb = int(mem.total // (1024 * 1024))
    return {
        "vram_used_mb": used_mb,
        "vram_total_mb": total_mb,
        "vram_pct": round((used_mb / total_mb) * 100, 1) if total_mb else 0.0,
        "gpu_util_pct": int(util.gpu),
        "gpu_temp_c": int(temp.value),
        "gpu_power_w": round(power_mw.value / 1000.0, 1),
        "gpu_clock_mhz": int(clock.value),
        "gpu_mem_bus_pct": int(util.memory),
    }
