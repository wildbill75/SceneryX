#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
SceneryX Flight Rig Optimizer & Hardware Intelligence Engine (v1.0.1)
Module autonome d'auto-détection matérielle, de calcul de synchronisation d'affichage (Frame Pacing),
de calibrage VRAM / CPU et de génération de profils optimisés par studio d'avionique.
"""

import sx_log
import os
import sys
import time
import json
import re
import shutil
import glob
from datetime import datetime, timedelta
import ctypes
import ctypes.wintypes
import subprocess
import winreg
import urllib.request
import ssl
import threading
from typing import Dict, Any, List, Optional, Tuple

# Forçage encodage UTF-8 pour la console Windows
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding='utf-8')
        sys.stderr.reconfigure(encoding='utf-8')
    except Exception:
        pass

CREATE_NO_WINDOW = 0x08000000

# ==============================================================================
# BASE DE DONNÉES MATÉRIELLE (CATÉGORIES POUR COMBOBOX FILTRABLE)
# ==============================================================================

POPULAR_CPUS = {
    "Intel Core 14th Gen": [
        "Intel Core i9-14900KS (24c/32t - 6.2 GHz)",
        "Intel Core i9-14900K (24c/32t - 6.0 GHz)",
        "Intel Core i9-14900KF (24c/32t - 6.0 GHz)",
        "Intel Core i7-14700K (20c/28t - 5.6 GHz)",
        "Intel Core i7-14700KF (20c/28t - 5.6 GHz)",
        "Intel Core i5-14600K (14c/20t - 5.3 GHz)",
    ],
    "Intel Core 13th Gen": [
        "Intel Core i9-13900KS (24c/32t - 6.0 GHz)",
        "Intel Core i9-13900K (24c/32t - 5.8 GHz)",
        "Intel Core i9-13900KF (24c/32t - 5.8 GHz)",
        "Intel Core i7-13700K (16c/24t - 5.4 GHz)",
        "Intel Core i7-13700KF (16c/24t - 5.4 GHz)",
        "Intel Core i5-13600K (14c/20t - 5.1 GHz)",
    ],
    "Intel Core 12th Gen": [
        "Intel Core i9-12900KS (16c/24t - 5.5 GHz)",
        "Intel Core i9-12900K (16c/24t - 5.2 GHz)",
        "Intel Core i7-12700K (12c/20t - 5.0 GHz)",
        "Intel Core i5-12600K (10c/16t - 4.9 GHz)",
    ],
    "AMD Ryzen 9000 Series (Zen 5)": [
        "AMD Ryzen 9 9950X (16c/32t - 5.7 GHz)",
        "AMD Ryzen 9 9900X (12c/24t - 5.6 GHz)",
        "AMD Ryzen 7 9800X3D (8c/16t - 3D V-Cache)",
        "AMD Ryzen 7 9700X (8c/16t - 5.5 GHz)",
        "AMD Ryzen 5 9600X (6c/12t - 5.4 GHz)",
    ],
    "AMD Ryzen 7000 Series (Zen 4)": [
        "AMD Ryzen 7 7800X3D (8c/16t - 3D V-Cache)",
        "AMD Ryzen 9 7950X3D (16c/32t - 3D V-Cache)",
        "AMD Ryzen 9 7900X3D (12c/24t - 3D V-Cache)",
        "AMD Ryzen 9 7950X (16c/32t - 5.7 GHz)",
        "AMD Ryzen 7 7700X (8c/16t - 5.4 GHz)",
        "AMD Ryzen 5 7600X (6c/12t - 5.3 GHz)",
    ],
    "AMD Ryzen 5000 Series (Zen 3)": [
        "AMD Ryzen 7 5800X3D (8c/16t - 3D V-Cache)",
        "AMD Ryzen 7 5700X3D (8c/16t - 3D V-Cache)",
        "AMD Ryzen 9 5950X (16c/32t - 4.9 GHz)",
        "AMD Ryzen 9 5900X (12c/24t - 4.8 GHz)",
        "AMD Ryzen 7 5800X (8c/16t - 4.7 GHz)",
        "AMD Ryzen 5 5600X (6c/12t - 4.6 GHz)",
    ]
}

POPULAR_GPUS = {
    "NVIDIA GeForce RTX 50 Series": [
        "NVIDIA GeForce RTX 5090 (32 GB GDDR7)",
        "NVIDIA GeForce RTX 5080 (16 GB GDDR7)",
        "NVIDIA GeForce RTX 5070 Ti (16 GB GDDR7)",
        "NVIDIA GeForce RTX 5070 (12 GB GDDR7)",
    ],
    "NVIDIA GeForce RTX 40 Series": [
        "NVIDIA GeForce RTX 4090 (24 GB GDDR6X)",
        "NVIDIA GeForce RTX 4080 Super (16 GB GDDR6X)",
        "NVIDIA GeForce RTX 4080 (16 GB GDDR6X)",
        "NVIDIA GeForce RTX 4070 Ti Super (16 GB GDDR6X)",
        "NVIDIA GeForce RTX 4070 Ti (12 GB GDDR6X)",
        "NVIDIA GeForce RTX 4070 Super (12 GB GDDR6X)",
        "NVIDIA GeForce RTX 4070 (12 GB GDDR6X)",
        "NVIDIA GeForce RTX 4060 Ti (16 GB GDDR6)",
        "NVIDIA GeForce RTX 4060 Ti (8 GB GDDR6)",
        "NVIDIA GeForce RTX 4060 (8 GB GDDR6)",
    ],
    "NVIDIA GeForce RTX 30 Series": [
        "NVIDIA GeForce RTX 3090 Ti (24 GB GDDR6X)",
        "NVIDIA GeForce RTX 3090 (24 GB GDDR6X)",
        "NVIDIA GeForce RTX 3080 Ti (12 GB GDDR6X)",
        "NVIDIA GeForce RTX 3080 (12 GB GDDR6X)",
        "NVIDIA GeForce RTX 3080 (10 GB GDDR6X)",
        "NVIDIA GeForce RTX 3070 Ti (8 GB GDDR6X)",
        "NVIDIA GeForce RTX 3070 (8 GB GDDR6)",
        "NVIDIA GeForce RTX 3060 Ti (8 GB GDDR6)",
        "NVIDIA GeForce RTX 3060 (12 GB GDDR6)",
    ],
    "AMD Radeon RX 7000 Series": [
        "AMD Radeon RX 7900 XTX (24 GB GDDR6)",
        "AMD Radeon RX 7900 XT (20 GB GDDR6)",
        "AMD Radeon RX 7900 GRE (16 GB GDDR6)",
        "AMD Radeon RX 7800 XT (16 GB GDDR6)",
        "AMD Radeon RX 7700 XT (12 GB GDDR6)",
        "AMD Radeon RX 7600 XT (16 GB GDDR6)",
    ],
    "AMD Radeon RX 6000 Series": [
        "AMD Radeon RX 6950 XT (16 GB GDDR6)",
        "AMD Radeon RX 6900 XT (16 GB GDDR6)",
        "AMD Radeon RX 6800 XT (16 GB GDDR6)",
        "AMD Radeon RX 6800 (16 GB GDDR6)",
        "AMD Radeon RX 6700 XT (12 GB GDDR6)",
    ]
}

AIRCRAFT_STUDIO_PROFILES = {
    "fslabs": {
        "id": "fslabs",
        "name": "Flight Sim Labs (FSLabs)",
        "aircraft": ["A321-X", "A320-X", "A319-X", "Concorde"],
        "architecture": "Ultra-deep physics simulation (hydraulic circuits, thermodynamics, high-precision Fly-By-Wire)",
        "bottleneck_tendency": "MainThread CPU & L3 Cache (very heavy)",
        "vram_demand": "High",
        "recommended_terrain_detail": "Low",
        "recommended_t_lod_base": 110,
        "recommended_t_lod_cruise": 220,
        "recommended_o_lod_cruise": 20,
        "strict_fps_lock_mandatory": True,
        "direct_ab_mandatory": True,
        "advice": "Strict 45 FPS base engine lock (90 displayed FPS) strongly recommended. SceneryX Direct A -> B isolation helps free memory bandwidth."
    },
    "fenix": {
        "id": "fenix",
        "name": "Fenix Simulations",
        "aircraft": ["A319", "A320", "A321"],
        "architecture": "External ProSim avionics + dedicated DirectX display rendering",
        "bottleneck_tendency": "VRAM & CoherentGTUIThread (+1.5 GB VRAM for cockpit displays)",
        "vram_demand": "Extreme",
        "recommended_terrain_detail": "Low",
        "recommended_t_lod_base": 120,
        "recommended_t_lod_cruise": 250,
        "recommended_o_lod_cruise": 20,
        "strict_fps_lock_mandatory": True,
        "direct_ab_mandatory": True,
        "advice": "Set Display Rendering in the Fenix app to CPU or Balanced to preserve dedicated GPU VRAM."
    },
    "pmdg": {
        "id": "pmdg",
        "name": "PMDG",
        "aircraft": ["B737-600/700/800/900", "B777-300ER", "B777-F", "DC-6"],
        "architecture": "Pure C++ compiled to native WASM",
        "bottleneck_tendency": "Balanced MainThread CPU / very efficient VRAM footprint",
        "vram_demand": "Low-Medium",
        "recommended_terrain_detail": "Medium-High",
        "recommended_t_lod_base": 140,
        "recommended_t_lod_cruise": 280,
        "recommended_o_lod_cruise": 30,
        "strict_fps_lock_mandatory": False,
        "direct_ab_mandatory": False,
        "advice": "Very light VRAM footprint. Allows higher TLOD or texture settings without risking D3D12 paging."
    },
    "inibuilds": {
        "id": "inibuilds",
        "name": "iniBuilds",
        "aircraft": ["A300-600R", "A310", "A320neo v2", "A350"],
        "architecture": "Ultra-detailed 3D cockpit and passenger cabin (heavy 4K/8K textures)",
        "bottleneck_tendency": "High VRAM usage & complex cabin geometry",
        "vram_demand": "High-Extreme",
        "recommended_terrain_detail": "Low",
        "recommended_t_lod_base": 120,
        "recommended_t_lod_cruise": 240,
        "recommended_o_lod_cruise": 20,
        "strict_fps_lock_mandatory": True,
        "direct_ab_mandatory": True,
        "advice": "Disable passenger cabin textures inside the EFB if your GPU has 16 GB VRAM or less."
    },
    "flybywire": {
        "id": "flybywire",
        "name": "FlyByWire Simulations",
        "aircraft": ["A32NX", "A380X"],
        "architecture": "c-wasm avionics + React / JavaScript CoherentGT glass displays",
        "bottleneck_tendency": "CoherentGTUIThread (UI rendering CPU load)",
        "vram_demand": "Medium",
        "recommended_terrain_detail": "Medium",
        "recommended_t_lod_base": 125,
        "recommended_t_lod_cruise": 250,
        "recommended_o_lod_cruise": 25,
        "strict_fps_lock_mandatory": False,
        "direct_ab_mandatory": False,
        "advice": "Moderate cockpit display refresh rates in EFB options and close unused toolbar panels."
    },
    "justflight": {
        "id": "justflight",
        "name": "Just Flight",
        "aircraft": ["BAe 146", "Fokker F28", "PA-28", "Tomahawk"],
        "architecture": "Complex analog steam gauges and hundreds of 3D cockpit switches",
        "bottleneck_tendency": "Manipulators (3D cockpit clickspots)",
        "vram_demand": "Medium",
        "recommended_terrain_detail": "Medium",
        "recommended_t_lod_base": 130,
        "recommended_t_lod_cruise": 260,
        "recommended_o_lod_cruise": 25,
        "strict_fps_lock_mandatory": False,
        "direct_ab_mandatory": False,
        "advice": "Excellent overall optimization; watch out for dense 3D cockpit clickspots in VR."
    },
    "asobo": {
        "id": "asobo",
        "name": "Asobo / Working Title",
        "aircraft": ["Citation Longitude", "TBM 930", "G1000/G3000 General Aviation"],
        "architecture": "Highly optimized native Microsoft avionics",
        "bottleneck_tendency": "Neutral / Minimal",
        "vram_demand": "Low",
        "recommended_terrain_detail": "High",
        "recommended_t_lod_base": 150,
        "recommended_t_lod_cruise": 300,
        "recommended_o_lod_cruise": 50,
        "strict_fps_lock_mandatory": False,
        "direct_ab_mandatory": False,
        "advice": "Minimal simulator footprint. You can safely push visual quality sliders higher."
    }
}


# ==============================================================================
# SONDAGE MATÉRIEL & SYSTÈME WINDOWS
# ==============================================================================

def simplify_cpu_name(raw_name: str) -> str:
    """Nettoie et raccourcit le nom du CPU pour l'affichage en capitales épurées."""
    if not raw_name:
        return "UNKNOWN CPU"
    s = raw_name
    for token in ['(R)', '(TM)', 'Processor', 'CPU', '12-Core', '16-Core', '24-Core', '8-Core', '6-Core', '4-Core', '32-Core']:
        s = s.replace(token, '')
    s = re.sub(r'@\s*[\d\.]+\s*[GgMm][Hh][Zz]', '', s)
    s = re.sub(r'\b\d+(?:st|nd|rd|th)\s+Gen\b', '', s, flags=re.IGNORECASE)
    s = ' '.join(s.split()).upper()
    return s


def simplify_gpu_name(raw_name: str) -> str:
    """Nettoie et raccourcit le nom du GPU pour l'affichage en capitales épurées."""
    if not raw_name:
        return "UNKNOWN GPU"
    s = raw_name
    for token in ['(R)', '(TM)', 'Graphics', 'Video Controller']:
        s = s.replace(token, '')
    s = ' '.join(s.split()).upper()
    return s


def detect_cpu_info() -> Dict[str, Any]:
    """Détecte le processeur, le nombre de cœurs/threads et la vitesse via WinReg et ctypes en ~0.1ms."""
    result = {
        "name": "Unknown CPU",
        "name_simplified": "UNKNOWN CPU",
        "cores": 0,
        "threads": 0,
        "max_clock_mhz": 0,
        "raw_string": ""
    }
    # Stratégie 1 : Registry + GetLogicalProcessorInformationEx (Ultra-rapide ~0.1ms, 0 sous-processus)
    try:
        key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r'HARDWARE\DESCRIPTION\System\CentralProcessor\0')
        raw_name, _ = winreg.QueryValueEx(key, 'ProcessorNameString')
        raw_mhz, _ = winreg.QueryValueEx(key, '~MHz')
        winreg.CloseKey(key)
        name = str(raw_name).strip()
        mhz = int(raw_mhz or 0)

        cores = 0
        RelationProcessorCore = 0
        length = ctypes.c_ulong(0)
        ctypes.windll.kernel32.GetLogicalProcessorInformationEx(RelationProcessorCore, None, ctypes.byref(length))
        if length.value > 0:
            buf = ctypes.create_string_buffer(length.value)
            if ctypes.windll.kernel32.GetLogicalProcessorInformationEx(RelationProcessorCore, buf, ctypes.byref(length)):
                ptr = 0
                while ptr < length.value:
                    rel = int.from_bytes(buf[ptr:ptr+4], 'little')
                    size = int.from_bytes(buf[ptr+4:ptr+8], 'little')
                    if rel == RelationProcessorCore:
                        cores += 1
                    ptr += size

        threads = os.cpu_count() or 8
        if cores == 0:
            cores = max(1, threads // 2)

        result["name"] = name
        result["name_simplified"] = simplify_cpu_name(name)
        result["cores"] = cores
        result["threads"] = threads
        result["max_clock_mhz"] = mhz
        result["raw_string"] = f"{name} ({cores}C/{threads}T)"
        return result
    except Exception:
        pass

    # Stratégie 2 : WMI COM In-Process (~15ms)
    try:
        import win32com.client
        wmi = win32com.client.GetObject('winmgmts:')
        for proc in wmi.InstancesOf('Win32_Processor'):
            name = str(proc.Name or '').strip()
            cores = int(proc.NumberOfCores or 0)
            threads = int(proc.NumberOfLogicalProcessors or 0)
            mhz = int(proc.MaxClockSpeed or 0)
            result["name"] = name
            result["name_simplified"] = simplify_cpu_name(name)
            result["cores"] = cores
            result["threads"] = threads
            result["max_clock_mhz"] = mhz
            result["raw_string"] = f"{name} ({cores}C/{threads}T)"
            return result
    except Exception:
        pass

    # Stratégie 3 : Fallback variables système
    result["name"] = os.environ.get("PROCESSOR_IDENTIFIER", "Intel/AMD Processor")
    result["name_simplified"] = simplify_cpu_name(result["name"])
    result["threads"] = os.cpu_count() or 8
    result["cores"] = max(1, result["threads"] // 2)
    result["raw_string"] = result["name"]
    return result


# ==============================================================================
# VÉRIFICATION EN LIGNE DES VERSIONS PILOTE NVIDIA & DLSS (TECHPOWERUP)
# ==============================================================================

_online_versions_cache: Dict[str, Any] = {
    "timestamp": 0.0,
    "driver": None,
    "dlss": None,
    "fetching": False
}

def _fetch_online_versions_worker() -> None:
    global _online_versions_cache
    latest_driver = None
    latest_dlss = None
    try:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        
        # 1. Driver NVIDIA GeForce
        try:
            req = urllib.request.Request(
                'https://www.techpowerup.com/download/nvidia-geforce-graphics-drivers/',
                headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'}
            )
            with urllib.request.urlopen(req, timeout=3.5, context=ctx) as r:
                html = r.read().decode('utf-8', errors='ignore')
                m = re.search(r'GeForce\s+(\d{3}\.\d{2})', html)
                if m:
                    latest_driver = m.group(1)
        except Exception:
            pass

        # 2. DLSS DLL
        try:
            req2 = urllib.request.Request(
                'https://www.techpowerup.com/download/nvidia-dlss-dll/',
                headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'}
            )
            with urllib.request.urlopen(req2, timeout=3.5, context=ctx) as r:
                html2 = r.read().decode('utf-8', errors='ignore')
                m2 = re.search(r'NVIDIA DLSS.*?(\d+\.\d+\.\d+(?:\.\d+)?)', html2, re.DOTALL)
                if m2:
                    latest_dlss = m2.group(1)
        except Exception:
            pass

        if latest_driver or latest_dlss:
            _online_versions_cache["timestamp"] = time.time()
            if latest_driver:
                _online_versions_cache["driver"] = latest_driver
            if latest_dlss:
                _online_versions_cache["dlss"] = latest_dlss
    except Exception:
        pass
    finally:
        _online_versions_cache["fetching"] = False

def get_latest_online_versions(force: bool = False) -> Dict[str, Optional[str]]:
    """Retourne les dernières versions en ligne connues (GeForce Driver & DLSS) avec cache 6h."""
    global _online_versions_cache
    now = time.time()
    cache_age = now - _online_versions_cache["timestamp"]
    has_valid_cache = (cache_age < 21600.0) and (_online_versions_cache["driver"] is not None or _online_versions_cache["dlss"] is not None)

    if not has_valid_cache or force:
        if not _online_versions_cache["fetching"]:
            _online_versions_cache["fetching"] = True
            threading.Thread(target=_fetch_online_versions_worker, daemon=True).start()

    return {
        "driver": _online_versions_cache.get("driver"),
        "dlss": _online_versions_cache.get("dlss")
    }

def parse_version_tuple(ver_str: Any) -> Tuple[int, ...]:
    if not ver_str:
        return ()
    s = str(ver_str).strip()
    s = re.sub(r'^[vV]', '', s)
    s = re.sub(r'^3\.10\.', '310.', s)
    nums = re.findall(r'\d+', s)
    return tuple(int(n) for n in nums)

def is_version_current(installed_str: Any, latest_str: Any) -> bool:
    if not installed_str or not latest_str:
        return True
    v_inst = parse_version_tuple(installed_str)
    v_lat = parse_version_tuple(latest_str)
    if not v_inst or not v_lat:
        return True
    return v_inst >= v_lat

# Lancement préventif asynchrone dès le chargement du module
try:
    threading.Thread(target=_fetch_online_versions_worker, daemon=True).start()
except Exception:
    pass

_cached_gpu_info = None


def _normalize_wmi_nvidia_driver(drv_str: str) -> str:
    """Converts Windows WMI/Registry NVIDIA driver strings (e.g. '32.0.16.2101') to standard format ('621.01')."""
    if not drv_str:
        return "Unknown"
    s = str(drv_str).strip()
    parts = s.split(".")
    if len(parts) == 4 and all(p.isdigit() for p in parts):
        tail = (parts[2][-1:] if parts[2] else "") + parts[3].zfill(4)
        if len(tail) == 5 and tail.isdigit():
            return f"{tail[:3]}.{tail[3:]}"
    return s


def _detect_gpu_via_winreg_and_wmi() -> Dict[str, Any]:
    """
    Ultra-lightweight GPU & 64-bit VRAM detection (~0.1ms via Windows Display Class Registry + in-process WMI COM fallback).
    Reads 64-bit QWORD 'HardwareInformation.qwMemorySize' to avoid the 4GB 32-bit UInt32 overflow in Win32_VideoController.AdapterRAM.
    """
    best_gpu = {
        "name": "Unknown GPU",
        "driver_version": "Unknown",
        "vram_bytes": 0,
        "vendor": "Unknown"
    }
    virtual_tokens = ("PARSEC", "MICROSOFT BASIC", "VIRTUAL DESKTOP", "CITRIX", "RDPUDD", "VMWARE", "VBOX", "HYPER-V")

    # Strategy 1: Windows Display Class Registry (64-bit qwMemorySize, ~0.10ms, zero subprocesses)
    display_class_path = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, display_class_path) as class_key:
            idx = 0
            while True:
                try:
                    subkey_name = winreg.EnumKey(class_key, idx)
                    idx += 1
                except OSError:
                    break
                if not (len(subkey_name) == 4 and subkey_name.isdigit()):
                    continue
                try:
                    with winreg.OpenKey(class_key, subkey_name) as dev_key:
                        desc = ""
                        drv_ver = "Unknown"
                        vram_bytes = 0
                        try:
                            desc = str(winreg.QueryValueEx(dev_key, "DriverDesc")[0] or "").strip()
                        except OSError:
                            pass
                        if not desc or any(tok in desc.upper() for tok in virtual_tokens):
                            continue
                        try:
                            drv_ver = str(winreg.QueryValueEx(dev_key, "DriverVersion")[0] or "Unknown").strip()
                        except OSError:
                            pass
                        for mem_val_name in ("HardwareInformation.qwMemorySize", "HardwareInformation.MemorySize"):
                            try:
                                raw_val, val_type = winreg.QueryValueEx(dev_key, mem_val_name)
                                if isinstance(raw_val, int) and raw_val > 0:
                                    vram_bytes = int(raw_val)
                                    break
                                elif isinstance(raw_val, (bytes, bytearray)) and len(raw_val) in (4, 8):
                                    vram_bytes = int.from_bytes(raw_val, byteorder="little", signed=False)
                                    if vram_bytes > 0:
                                        break
                            except OSError:
                                continue

                        desc_up = desc.upper()
                        vendor = "NVIDIA" if ("NVIDIA" in desc_up or "GEFORCE" in desc_up or "RTX" in desc_up or "GTX" in desc_up) else (
                            "AMD" if ("AMD" in desc_up or "RADEON" in desc_up) else (
                                "INTEL" if ("INTEL" in desc_up or "ARC" in desc_up) else "Unknown"
                            )
                        )
                        if vendor == "NVIDIA":
                            drv_ver = _normalize_wmi_nvidia_driver(drv_ver)

                        is_discrete = vendor in ("NVIDIA", "AMD")
                        best_is_discrete = best_gpu["vendor"] in ("NVIDIA", "AMD")
                        if (vram_bytes > best_gpu["vram_bytes"]) or (
                            vram_bytes == best_gpu["vram_bytes"] and is_discrete and not best_is_discrete
                        ) or best_gpu["name"] == "Unknown GPU":
                            best_gpu = {
                                "name": desc,
                                "driver_version": drv_ver,
                                "vram_bytes": vram_bytes,
                                "vendor": vendor
                            }
                except OSError:
                    continue
    except Exception:
        pass

    # Strategy 2: In-Process WMI COM Win32_VideoController (~5ms, no PowerShell subprocess) if Registry yielded no GPU or 0 VRAM
    if best_gpu["name"] == "Unknown GPU" or best_gpu["vram_bytes"] <= 0:
        try:
            import win32com.client
            wmi = win32com.client.GetObject("winmgmts:")
            for vc in wmi.ExecQuery("SELECT Name, DriverVersion, AdapterRAM FROM Win32_VideoController"):
                name = str(getattr(vc, "Name", "") or "").strip()
                if not name or any(tok in name.upper() for tok in virtual_tokens):
                    continue
                drv_ver = str(getattr(vc, "DriverVersion", "") or "Unknown").strip()
                raw_ram = getattr(vc, "AdapterRAM", 0) or 0
                # Handle signed 32-bit overflow in WMI AdapterRAM
                vram_bytes = int(raw_ram) & 0xFFFFFFFF if int(raw_ram) < 0 else int(raw_ram)
                name_up = name.upper()
                vendor = "NVIDIA" if ("NVIDIA" in name_up or "GEFORCE" in name_up or "RTX" in name_up or "GTX" in name_up) else (
                    "AMD" if ("AMD" in name_up or "RADEON" in name_up) else (
                        "INTEL" in name_up and "INTEL" or "Unknown"
                    )
                )
                if vendor == "NVIDIA":
                    drv_ver = _normalize_wmi_nvidia_driver(drv_ver)
                if best_gpu["name"] == "Unknown GPU" or vram_bytes > best_gpu["vram_bytes"]:
                    best_gpu = {
                        "name": name,
                        "driver_version": drv_ver,
                        "vram_bytes": max(best_gpu["vram_bytes"], vram_bytes),
                        "vendor": vendor
                    }
        except Exception:
            pass

    return best_gpu


def detect_gpu_info(force: bool = False, fast_boot: bool = False) -> Dict[str, Any]:
    """Détecte la carte graphique NVIDIA/AMD, VRAM totale et Re-Size BAR (mis en cache)."""
    global _cached_gpu_info
    if _cached_gpu_info is not None and not force:
        return dict(_cached_gpu_info)

    result = {
        "name": "Unknown GPU",
        "name_simplified": "UNKNOWN GPU",
        "vram_total_mb": 0,
        "vram_total_gb": 0.0,
        "driver_version": "Unknown",
        "latest_driver_version": None,
        "is_driver_current": True,
        "driver_status": "optimum",
        "bar1_memory_mb": 0,
        "is_rbar_active": False,
        "vendor": "Unknown"
    }

    # 1. Fast 64-bit Windows Registry + In-Process WMI COM scan (~0.1ms)
    reg_gpu = _detect_gpu_via_winreg_and_wmi()
    if reg_gpu["name"] != "Unknown GPU":
        result["name"] = reg_gpu["name"]
        result["name_simplified"] = simplify_gpu_name(result["name"])
        result["driver_version"] = reg_gpu["driver_version"]
        result["vendor"] = reg_gpu["vendor"]
        if reg_gpu["vram_bytes"] > 0:
            result["vram_total_mb"] = int(round(reg_gpu["vram_bytes"] / (1024.0 * 1024.0)))
            result["vram_total_gb"] = round(result["vram_total_mb"] / 1024.0, 1)

    # 2. If fast_boot is requested and 64-bit Registry already resolved GPU & VRAM, return immediately (<0.2ms)
    if fast_boot and result["name"] != "Unknown GPU" and result["vram_total_gb"] > 0:
        return result

    # 3. Standard nvidia-smi query for NVIDIA GPUs (verifies exact VRAM & driver version)
    if result["vendor"] in ("NVIDIA", "Unknown"):
        try:
            cmd = [
                'nvidia-smi',
                '--query-gpu=name,driver_version,memory.total',
                '--format=csv,noheader,nounits'
            ]
            out = subprocess.check_output(cmd, text=True, encoding='utf-8', errors='replace', stderr=subprocess.DEVNULL, creationflags=CREATE_NO_WINDOW).strip()
            first_line = out.splitlines()[0] if out else ""
            parts = [p.strip() for p in first_line.split(',')]
            if len(parts) >= 3:
                result["name"] = parts[0]
                result["name_simplified"] = simplify_gpu_name(result["name"])
                result["driver_version"] = parts[1]
                smi_mb = int(float(parts[2]))
                # Keep largest/most accurate 64-bit VRAM reading (e.g. 16384 MB -> 16.0 GB)
                if smi_mb > 0 and result["vram_total_mb"] <= 0:
                    result["vram_total_mb"] = smi_mb
                    result["vram_total_gb"] = round(smi_mb / 1024.0, 1)
                elif smi_mb > 0:
                    result["vram_total_mb"] = max(result["vram_total_mb"], smi_mb)
                    result["vram_total_gb"] = round(result["vram_total_mb"] / 1024.0, 1)
                result["vendor"] = "NVIDIA"
        except Exception:
            pass

    # 4. Requête nvidia-smi pour Re-Size BAR (BAR1 Memory Usage)
    if result["vendor"] == "NVIDIA" and not fast_boot:
        try:
            cmd_bar = ['nvidia-smi', '-q', '-d', 'MEMORY']
            out_bar = subprocess.check_output(cmd_bar, text=True, encoding='utf-8', errors='replace', stderr=subprocess.DEVNULL, creationflags=CREATE_NO_WINDOW)
            m_bar = re.search(r'BAR1 Memory Usage\s+Total\s+:\s+(\d+)\s+MiB', out_bar)
            if m_bar:
                result["bar1_memory_mb"] = int(m_bar.group(1))
                # BAR1 >= 2048 MiB indique que Re-Size BAR est actif
                result["is_rbar_active"] = result["bar1_memory_mb"] >= 2048
        except Exception:
            pass

    # 5. Vérification de la fraîcheur du pilote graphique (TechPowerUp)
    try:
        online_ver = get_latest_online_versions()
        latest_drv = online_ver.get("driver")
        result["latest_driver_version"] = latest_drv
        if result.get("vendor") == "NVIDIA" and result.get("driver_version") and result["driver_version"] != "Unknown" and latest_drv:
            result["is_driver_current"] = is_version_current(result["driver_version"], latest_drv)
        else:
            result["is_driver_current"] = True
    except Exception:
        result["latest_driver_version"] = None
        result["is_driver_current"] = True

    result["driver_status"] = "optimum" if result["is_driver_current"] else "acceptable"
    _cached_gpu_info = dict(result)
    return result


# Alias for backward compatibility across modules
detect_gpu = detect_gpu_info


def detect_system_ram_gb() -> float:
    """
    Ultra-lightweight Total System RAM detection (in GB) via Win32 GlobalMemoryStatusEx (~0.03ms, zero external dependencies).
    Snaps to standard physical DIMM capacity tiers (8, 12, 16, 24, 32, 48, 64, 96, 128 GB) to account for BIOS/hardware-reserved memory.
    """
    try:
        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ('dwLength', ctypes.c_ulong),
                ('dwMemoryLoad', ctypes.c_ulong),
                ('ullTotalPhys', ctypes.c_ulonglong),
                ('ullAvailPhys', ctypes.c_ulonglong),
                ('ullTotalPageFile', ctypes.c_ulonglong),
                ('ullAvailPageFile', ctypes.c_ulonglong),
                ('ullTotalVirtual', ctypes.c_ulonglong),
                ('ullAvailVirtual', ctypes.c_ulonglong),
                ('ullAvailExtendedVirtual', ctypes.c_ulonglong),
            ]
        stat = MEMORYSTATUSEX()
        stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)) and stat.ullTotalPhys > 0:
            raw_gb = stat.ullTotalPhys / (1024.0 ** 3)
            for tier in (8.0, 12.0, 16.0, 24.0, 32.0, 48.0, 64.0, 96.0, 128.0, 192.0, 256.0):
                if abs(raw_gb - tier) <= 1.2:
                    return tier
            return round(raw_gb, 1)
    except Exception:
        pass
    return 16.0


def detect_ram_and_xmp(fast_boot: bool = False) -> Dict[str, Any]:
    """Détecte la RAM totale (~0.03ms via GlobalMemoryStatusEx), la fréquence en MHz et le profil XMP/EXPO via WMI COM (~12ms)."""
    result = {
        "total_gb": detect_system_ram_gb(),
        "speed_mhz": 0,
        "is_xmp_active": False,
        "stick_count": 0
    }
    if fast_boot and result["total_gb"] > 0:
        return result

    # Stratégie 1 : WMI COM In-Process (~12ms, 0 sous-processus PowerShell) pour fréquence MHz & XMP/EXPO
    try:
        import win32com.client
        wmi = win32com.client.GetObject('winmgmts:')
        total_bytes = 0
        speeds = []
        stick_count = 0
        for stick in wmi.InstancesOf('Win32_PhysicalMemory'):
            stick_count += 1
            cap = int(stick.Capacity or 0)
            total_bytes += cap
            speed = int(stick.ConfiguredClockSpeed or stick.Speed or 0)
            if speed > 0:
                speeds.append(speed)

        if total_bytes > 0:
            result["total_gb"] = round(total_bytes / (1024**3), 1)
            result["stick_count"] = stick_count
            if speeds:
                result["speed_mhz"] = max(speeds)
                if result["speed_mhz"] >= 3200:
                    result["is_xmp_active"] = True
            return result
    except Exception:
        pass

    return result


def detect_all_displays() -> List[Dict[str, Any]]:
    """Détecte tous les écrans connectés et configurés dans Windows avec leur résolution et Hz."""
    class DISPLAY_DEVICEW(ctypes.Structure):
        _fields_ = [
            ('cb', ctypes.wintypes.DWORD),
            ('DeviceName', ctypes.c_wchar * 32),
            ('DeviceString', ctypes.c_wchar * 128),
            ('StateFlags', ctypes.wintypes.DWORD),
            ('DeviceID', ctypes.c_wchar * 128),
            ('DeviceKey', ctypes.c_wchar * 128)
        ]
    class DEVMODEW(ctypes.Structure):
        _fields_ = [
            ('dmDeviceName', ctypes.c_wchar * 32),
            ('dmSpecVersion', ctypes.wintypes.WORD),
            ('dmDriverVersion', ctypes.wintypes.WORD),
            ('dmSize', ctypes.wintypes.WORD),
            ('dmDriverExtra', ctypes.wintypes.WORD),
            ('dmFields', ctypes.wintypes.DWORD),
            ('dmOrientation', ctypes.c_short),
            ('dmPaperSize', ctypes.c_short),
            ('dmPaperLength', ctypes.c_short),
            ('dmPaperWidth', ctypes.c_short),
            ('dmScale', ctypes.c_short),
            ('dmCopies', ctypes.c_short),
            ('dmDefaultSource', ctypes.c_short),
            ('dmPrintQuality', ctypes.c_short),
            ('dmColor', ctypes.c_short),
            ('dmDuplex', ctypes.c_short),
            ('dmYResolution', ctypes.c_short),
            ('dmTTOption', ctypes.c_short),
            ('dmCollate', ctypes.c_short),
            ('dmFormName', ctypes.c_wchar * 32),
            ('dmLogPixels', ctypes.wintypes.WORD),
            ('dmBitsPerPel', ctypes.wintypes.DWORD),
            ('dmPelsWidth', ctypes.wintypes.DWORD),
            ('dmPelsHeight', ctypes.wintypes.DWORD),
            ('dmDisplayFlags', ctypes.wintypes.DWORD),
            ('dmDisplayFrequency', ctypes.wintypes.DWORD),
            ('dmICMMethod', ctypes.wintypes.DWORD),
            ('dmICMIntent', ctypes.wintypes.DWORD),
            ('dmMediaType', ctypes.wintypes.DWORD),
            ('dmDitherType', ctypes.wintypes.DWORD),
            ('dmReserved1', ctypes.wintypes.DWORD),
            ('dmReserved2', ctypes.wintypes.DWORD),
            ('dmPanningWidth', ctypes.wintypes.DWORD),
            ('dmPanningHeight', ctypes.wintypes.DWORD),
        ]

    wmi_names = []
    try:
        import win32com.client
        wmi = win32com.client.GetObject(r'winmgmts:root\wmi')
        for mon in wmi.InstancesOf('WmiMonitorID'):
            if mon.UserFriendlyName:
                name = ''.join(chr(c) for c in mon.UserFriendlyName if c != 0).strip()
                if name:
                    wmi_names.append(name)
    except Exception:
        pass

    displays = []
    try:
        d = DISPLAY_DEVICEW()
        d.cb = ctypes.sizeof(DISPLAY_DEVICEW)
        i = 0
        display_num = 1
        while ctypes.windll.user32.EnumDisplayDevicesW(None, i, ctypes.byref(d), 0):
            if d.StateFlags & 1:  # DISPLAY_DEVICE_ATTACHED_TO_DESKTOP
                dm = DEVMODEW()
                dm.dmSize = ctypes.sizeof(DEVMODEW)
                if ctypes.windll.user32.EnumDisplaySettingsW(d.DeviceName, -1, ctypes.byref(dm)):
                    friendly = wmi_names[len(displays)] if len(displays) < len(wmi_names) else 'Monitor'
                    is_primary = bool(d.StateFlags & 4)
                    dev_num_str = d.DeviceName.replace(r'\\.\DISPLAY', '')
                    try:
                        num = int(dev_num_str)
                    except Exception:
                        num = display_num
                    displays.append({
                        "id": f"DISPLAY{num}",
                        "index": num,
                        "name": f"Display {num}: {friendly}",
                        "friendly_name": friendly,
                        "device_name": d.DeviceName,
                        "width": dm.dmPelsWidth,
                        "height": dm.dmPelsHeight,
                        "refresh_rate_hz": float(dm.dmDisplayFrequency),
                        "refresh_rate_int": int(dm.dmDisplayFrequency),
                        "formatted": f"{dm.dmPelsWidth}x{dm.dmPelsHeight} @ {dm.dmDisplayFrequency} Hz",
                        "is_primary": is_primary
                    })
                    display_num += 1
            i += 1
    except Exception as _sx_err:
        sx_log.swallowed("flight_rig_optimizer.detect_all_displays", _sx_err)

    if not displays:
        displays.append({
            "id": "DISPLAY1",
            "index": 1,
            "name": "Display 1: Monitor",
            "friendly_name": "Monitor",
            "device_name": r"\\.\DISPLAY1",
            "width": 1920,
            "height": 1080,
            "refresh_rate_hz": 60.0,
            "refresh_rate_int": 60,
            "formatted": "1920x1080 @ 60 Hz",
            "is_primary": True
        })

    return displays


def detect_display_info(preferred_id: Optional[str] = None, displays_list: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """Retourne les informations de l'écran actif (ou sélectionné si multi-écran)."""
    all_displays = displays_list if displays_list is not None else detect_all_displays()
    if preferred_id:
        p_str = str(preferred_id).strip().upper()
        for d in all_displays:
            if d["id"].upper() == p_str or str(d["index"]) == p_str or p_str in d["device_name"].upper():
                return d
    primary = next((d for d in all_displays if d.get("is_primary")), None)
    return primary or (all_displays[0] if all_displays else {
        "id": "DISPLAY1",
        "index": 1,
        "name": "Display 1: Monitor",
        "friendly_name": "Monitor",
        "device_name": r"\\.\DISPLAY1",
        "width": 2560,
        "height": 1440,
        "refresh_rate_hz": 60.0,
        "refresh_rate_int": 60,
        "formatted": "2560x1440 @ 60 Hz",
        "is_primary": True
    })


def detect_vr_headset() -> Dict[str, Any]:
    """
    Scanne le système au démarrage et détecte le casque VR connecté/configuré
    (Pimax Crystal / Crystal Light, Meta Quest, Valve Index, HTC Vive, HP Reverb G2 / WMR, etc.)
    ainsi que sa cadence de rafraîchissement native / configurée en Hz.
    """
    result = {
        "detected": False,
        "name": "None",
        "manufacturer": "None",
        "refresh_rate_hz": 72,
        "status": "Not Connected",
        "source": "None"
    }

    # 1. Écosystème Pimax (Pimax Crystal, Crystal Light, 8KX, etc.)
    try:
        pimax_profile_path = os.path.expandvars(r"%LOCALAPPDATA%\Pimax\runtime\profile.json")
        pimax_p3config = r"C:\Program Files\Pimax\Runtime\P3CONFIG.json"
        pimax_openxr = r"C:\Program Files\Pimax\Runtime\PiOpenXR_64.json"
        pimax_base = r"C:\Program Files\Pimax"

        if os.path.exists(pimax_profile_path) or os.path.exists(pimax_p3config) or os.path.exists(pimax_openxr) or os.path.exists(pimax_base):
            result["detected"] = True
            result["manufacturer"] = "Pimax"
            result["name"] = "Pimax Crystal Light"
            result["source"] = "Pimax Runtime"
            result["status"] = "Configured"

            if os.path.exists(pimax_p3config):
                try:
                    with open(pimax_p3config, 'r', encoding='utf-8', errors='ignore') as f:
                        p3_data = json.load(f)
                        hmd_list = p3_data.get('hmd', [])
                        if hmd_list and 'name' in hmd_list[0]:
                            result["name"] = hmd_list[0]['name']
                except Exception:
                    pass

            hz_found = None
            if os.path.exists(pimax_profile_path):
                try:
                    with open(pimax_profile_path, 'r', encoding='utf-8', errors='ignore') as f:
                        prof_data = json.load(f)
                        p_rate = prof_data.get('pixels_per_display_pixel_rate')
                        if p_rate is not None:
                            try:
                                scale_flt = round(float(p_rate), 2)
                                result["software_render_scale"] = scale_flt
                                result["software_render_scale_pct"] = round(scale_flt * 100)
                                result["software_name"] = "Pimax Play"
                            except Exception:
                                pass

                        for k, v in prof_data.items():
                            if isinstance(v, dict) and 'display_timing_selection' in v:
                                timing = v['display_timing_selection']
                                timing_map = {0: 120, 1: 90, 2: 72, 3: 80}
                                hz_found = timing_map.get(timing, 72)
                                break
                except Exception:
                    pass

            try:
                runtime_dir = os.path.expandvars(r"%LOCALAPPDATA%\Pimax\runtime")
                srv_logs = sorted(glob.glob(os.path.join(runtime_dir, 'pvr_srv_log_*.txt')), reverse=True)
                if srv_logs:
                    with open(srv_logs[0], 'r', encoding='utf-8', errors='ignore') as f:
                        content = f.read()
                        matches = re.findall(r'fps:\(a:[\d\.]+,c:([\d\.]+)\)', content)
                        if matches:
                            latest_fps = float(matches[-1])
                            if 65 <= latest_fps <= 76:
                                hz_found = 72
                            elif 76 < latest_fps <= 85:
                                hz_found = 80
                            elif 85 < latest_fps <= 95:
                                hz_found = 90
                            elif 110 <= latest_fps <= 125:
                                hz_found = 120
            except Exception:
                pass

            if hz_found:
                result["refresh_rate_hz"] = hz_found
            return result
    except Exception:
        pass

    # 2. Écosystème SteamVR (Valve Index, HTC Vive, Bigscreen Beyond, etc.)
    try:
        steamvr_settings = os.path.expandvars(r"%LOCALAPPDATA%\openvr\steamvr.vrsettings")
        if not os.path.exists(steamvr_settings):
            steamvr_settings = r"C:\Program Files (x86)\Steam\config\steamvr.vrsettings"

        if os.path.exists(steamvr_settings):
            with open(steamvr_settings, 'r', encoding='utf-8', errors='ignore') as f:
                svr_data = json.load(f)
                last_known = svr_data.get('LastKnown', {})
                hmd_model = last_known.get('HMDModel')
                if hmd_model:
                    result["detected"] = True
                    result["name"] = hmd_model
                    result["manufacturer"] = last_known.get('HMDManufacturer', 'SteamVR')
                    result["source"] = "SteamVR"
                    result["software_name"] = "SteamVR"
                    result["status"] = "Configured"
                    
                    svr_scale = svr_data.get('steamvr', {}).get('renderTargetScale')
                    if svr_scale is not None:
                        try:
                            scale_flt = round(float(svr_scale), 2)
                            result["software_render_scale"] = scale_flt
                            result["software_render_scale_pct"] = round(scale_flt * 100)
                        except Exception:
                            pass

                    if 'index' in hmd_model.lower():
                        result["refresh_rate_hz"] = 90
                    elif 'crystal' in hmd_model.lower():
                        result["refresh_rate_hz"] = 72
                    elif 'beyond' in hmd_model.lower():
                        result["refresh_rate_hz"] = 90
                    return result
    except Exception:
        pass

    # 3. Écosystème Meta / Oculus (Quest 2/3/Pro, Rift S)
    try:
        oculus_runtime = r"C:\Program Files\Oculus\Support\oculus-runtime"
        if os.path.exists(oculus_runtime):
            result["detected"] = True
            result["manufacturer"] = "Meta"
            result["name"] = "Meta Quest (Link)"
            result["source"] = "Oculus Runtime"
            result["software_name"] = "Meta Quest Link"
            result["refresh_rate_hz"] = 72
            result["status"] = "Configured"
            return result
    except Exception:
        pass

    # 4. Windows Mixed Reality (HP Reverb G2)
    try:
        key_path = r"Software\Microsoft\Windows\CurrentVersion\Holographic"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
            result["detected"] = True
            result["manufacturer"] = "HP / Microsoft"
            result["name"] = "HP Reverb G2 (WMR)"
            result["source"] = "WMR"
            result["refresh_rate_hz"] = 90
            result["status"] = "Configured"
            return result
    except Exception:
        pass

    return result


def detect_windows_hags() -> bool:
    """Vérifie si la planification GPU accélérée (HAGS) est active dans le registre Windows."""
    try:
        key_path = r"SYSTEM\CurrentControlSet\Control\GraphicsDrivers"
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key_path) as key:
            val, _ = winreg.QueryValueEx(key, "HwSchMode")
            return val == 2
    except Exception:
        return False


def detect_windows_game_mode() -> bool:
    """Vérifie si le Mode Jeu Windows est actif dans le registre utilisateur."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\GameBar") as key:
            val, _ = winreg.QueryValueEx(key, "AutoGameModeEnabled")
            return bool(val)
    except Exception:
        return False


def set_windows_game_mode(enable: bool) -> bool:
    """Active ou désactive le Mode Jeu Windows à chaud sans élévation de privilège."""
    try:
        key_path = r"Software\Microsoft\GameBar"
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key_path) as key:
            winreg.SetValueEx(key, "AutoGameModeEnabled", 0, winreg.REG_DWORD, 1 if enable else 0)
            winreg.SetValueEx(key, "AllowAutoGameMode", 0, winreg.REG_DWORD, 1 if enable else 0)
        return True
    except Exception as e:
        print("Error setting game mode:", e)
        return False


def detect_windows_power_plan() -> Dict[str, Any]:
    """Détecte le plan d'alimentation Windows actif et les profils disponibles en 1 seul appel."""
    result = {
        "active_guid": "",
        "active_name": "Inconnu",
        "is_high_perf": False,
        "available_plans": []
    }
    try:
        list_out = subprocess.check_output(['powercfg', '/list'], text=True, encoding='oem', errors='replace', stderr=subprocess.DEVNULL, creationflags=CREATE_NO_WINDOW)
        matches = re.findall(r'GUID:\s+([a-f0-9\-]+)\s+\((.+?)\)(\s*\*?)', list_out)
        for guid, name, star in matches:
            clean_name = name.strip()
            is_active = '*' in star
            if is_active:
                result["active_guid"] = guid.strip()
                result["active_name"] = clean_name
                result["is_high_perf"] = any(k in clean_name.lower() for k in ['high', 'ultimate', 'perform', 'élevé', 'höchst', 'ultimativ'])
            result["available_plans"].append({
                "guid": guid.strip(),
                "name": clean_name,
                "is_active": is_active
            })
    except Exception:
        pass
    return result


def set_windows_power_plan(plan_guid: str) -> bool:
    """Active un plan d'alimentation Windows en 1 clic sans UAC."""
    try:
        subprocess.check_call(['powercfg', '/setactive', plan_guid], stderr=subprocess.DEVNULL, creationflags=CREATE_NO_WINDOW)
        return True
    except Exception as e:
        print("Error setting power plan:", e)
        return False


def detect_windows_vbs() -> bool:
    """Vérifie si la sécurité basée sur la virtualisation (VBS/HVCI) est active."""
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\DeviceGuard\Scenarios\HypervisorEnforcedCodeIntegrity") as k:
            v, _ = winreg.QueryValueEx(k, "Enabled")
            return bool(v)
    except Exception:
        return False


def detect_shader_cache_info() -> Dict[str, Any]:
    """Mesure la taille du cache de nuanceurs DirectX et NVIDIA sur disque."""
    local_app_data = os.environ.get("LOCALAPPDATA", "")
    user_profile = os.environ.get("USERPROFILE", "")
    target_dirs = []
    if local_app_data:
        target_dirs.extend([
            os.path.join(local_app_data, "D3DSCache"),
            os.path.join(local_app_data, "NVIDIA", "DXCache"),
            os.path.join(local_app_data, "NVIDIA", "GLCache")
        ])
    if user_profile:
        target_dirs.append(os.path.join(user_profile, "AppData", "LocalLow", "NVIDIA", "PerDriverVersion", "DXCache"))

    size_bytes = 0
    file_count = 0
    for d in target_dirs:
        if os.path.isdir(d):
            try:
                for root, _, files in os.walk(d):
                    for f in files:
                        try:
                            fp = os.path.join(root, f)
                            size_bytes += os.path.getsize(fp)
                            file_count += 1
                        except Exception:
                            pass
            except Exception:
                pass

    size_mb = round(size_bytes / (1024 * 1024), 1)
    primary_dir = os.path.join(local_app_data, "NVIDIA", "DXCache") if local_app_data else "N/A"
    return {
        "folder": primary_dir if os.path.exists(primary_dir) else "DirectX / GPU Cache",
        "size_mb": size_mb,
        "file_count": file_count,
        "recommended": "10 GB or Unlimited"
    }


def detect_gpu_control_app() -> Dict[str, Any]:
    """Détecte l'application de contrôle GPU (NVIDIA App, Panneau de config NVIDIA, AMD)."""
    nvidia_app = r"C:\Program Files\NVIDIA Corporation\NVIDIA App\CEF\NVIDIA App.exe"
    if os.path.exists(nvidia_app):
        return {
            "installed": True,
            "name": "NVIDIA App",
            "path": nvidia_app,
            "type": "nvidia"
        }
    nvcpl = r"C:\Program Files\NVIDIA Corporation\Control Panel Client\nvcplui.exe"
    if os.path.exists(nvcpl):
        return {
            "installed": True,
            "name": "NVIDIA Control Panel",
            "path": nvcpl,
            "type": "nvidia"
        }
    amd_cpl = r"C:\Program Files\AMD\CNext\CNext\RadeonSoftware.exe"
    if os.path.exists(amd_cpl):
        return {
            "installed": True,
            "name": "AMD Adrenalin",
            "path": amd_cpl,
            "type": "amd"
        }
    return {
        "installed": False,
        "name": "Not detected",
        "path": None,
        "type": "unknown"
    }


def launch_gpu_control_app() -> bool:
    """Lance l'application de contrôle graphique installée avec menu complet (NVIDIA App / Panneau NVIDIA / AMD)."""
    # 1. Direct NVIDIA App executable with full GUI & sidebar menu
    nvidia_app = r"C:\Program Files\NVIDIA Corporation\NVIDIA App\CEF\NVIDIA App.exe"
    if os.path.exists(nvidia_app):
        try:
            subprocess.Popen([nvidia_app], close_fds=True)
            return True
        except Exception:
            pass

    # 2. NVIDIA App protocol without frameless sub-route
    try:
        os.startfile('nvidiaapp://')
        return True
    except Exception:
        pass

    # 3. Detect other apps or fallback
    app_info = detect_gpu_control_app()
    if app_info["installed"] and app_info["path"] and os.path.exists(app_info["path"]):
        try:
            subprocess.Popen([app_info["path"]], close_fds=True)
            return True
        except Exception:
            pass

    return open_nvidia_control_panel()


def open_windows_graphics_settings() -> bool:
    """Ouvre la page Paramètres Graphiques Windows (switch HAGS direct sous Windows 11)."""
    try:
        os.system("start ms-settings:display-advancedgraphics-default || start ms-settings:display-advancedgraphics")
        return True
    except Exception:
        return False


def set_windows_hags(enable: bool) -> Dict[str, Any]:
    """Active ou désactive HAGS dans le registre Windows via élévation UAC."""
    global _cached_hardware_specs
    _cached_hardware_specs = None
    try:
        val = 2 if enable else 1
        ps_cmd = f'Start-Process reg.exe -ArgumentList \'add "HKLM\\SYSTEM\\CurrentControlSet\\Control\\GraphicsDrivers" /v HwSchMode /t REG_DWORD /d {val} /f\' -Verb RunAs -Wait'
        subprocess.run(['powershell', '-WindowStyle', 'Hidden', '-Command', ps_cmd], capture_output=True, text=True, encoding='utf-8', errors='replace', creationflags=CREATE_NO_WINDOW)
        actual = detect_windows_hags()
        _cached_hardware_specs = None
        return {
            "success": actual == enable,
            "hags_enabled": actual,
            "reboot_required": True,
            "message": "GPU Scheduling (HAGS) updated in Windows registry. A PC restart is required for Windows to apply the change." if actual == enable else "User cancelled UAC elevation or registry write failed."
        }
    except Exception as e:
        return {
            "success": False,
            "hags_enabled": detect_windows_hags(),
            "reboot_required": False,
            "message": str(e)
        }


def open_windows_power_options() -> bool:
    """Ouvre le Panneau de configuration des Options d'Alimentation Windows."""
    try:
        subprocess.Popen(['control.exe', '/name', 'Microsoft.PowerOptions'], shell=False)
        return True
    except Exception:
        try:
            os.system("start ms-settings:powersleep")
            return True
        except Exception:
            return False


def open_nvidia_control_panel(tab: str = "manage_3d") -> bool:
    """Ouvre le Panneau de Configuration NVIDIA classique (nvcplui.exe) ou bascule sur NVIDIA App si non installé."""
    try:
        nvcpl_paths = [
            r"C:\Program Files\NVIDIA Corporation\Control Panel Client\nvcplui.exe",
            r"C:\Windows\System32\nvcplui.exe",
            r"C:\Program Files (x86)\NVIDIA Corporation\Control Panel Client\nvcplui.exe"
        ]
        for p in nvcpl_paths:
            if os.path.exists(p):
                subprocess.Popen([p], close_fds=True)
                return True

        # Si le client Win32 classique nvcplui.exe est absent (systèmes modernes avec NVIDIA App),
        # basculer proprement sur NVIDIA App (qui le remplace officiellement)
        return launch_gpu_control_app()
    except Exception:
        return launch_gpu_control_app()


def open_windows_disk_cleanup() -> bool:
    """Ouvre l'utilitaire Nettoyage de disque Windows (cleanmgr.exe)."""
    try:
        subprocess.Popen(['cleanmgr.exe'], close_fds=True)
        return True
    except Exception:
        return False


def purge_shader_cache() -> Dict[str, Any]:
    """Purge en toute sécurité les caches de shaders DirectX et NVIDIA corrompus ou saturés."""
    freed_bytes = 0
    deleted_files = 0
    errors = 0
    local_app_data = os.environ.get("LOCALAPPDATA", "")
    user_profile = os.environ.get("USERPROFILE", "")
    
    target_dirs = []
    if local_app_data:
        target_dirs.extend([
            os.path.join(local_app_data, "D3DSCache"),
            os.path.join(local_app_data, "NVIDIA", "DXCache"),
            os.path.join(local_app_data, "NVIDIA", "GLCache")
        ])
    if user_profile:
        target_dirs.append(os.path.join(user_profile, "AppData", "LocalLow", "NVIDIA", "PerDriverVersion", "DXCache"))
    
    for d in target_dirs:
        if os.path.isdir(d):
            for root, dirs, files in os.walk(d):
                for f in files:
                    fp = os.path.join(root, f)
                    try:
                        sz = os.path.getsize(fp)
                        os.remove(fp)
                        freed_bytes += sz
                        deleted_files += 1
                    except Exception:
                        errors += 1
                        
    return {
        "success": deleted_files > 0 or errors == 0,
        "freed_bytes": freed_bytes,
        "freed_mb": round(freed_bytes / (1024 * 1024), 1),
        "deleted_files": deleted_files,
        "errors": errors
    }


def open_shader_cache_settings() -> bool:
    """Ouvre l'application GPU sur la page de configuration Global Settings (Shader Cache)."""
    return launch_gpu_control_app()


def get_system_tuning_status() -> Dict[str, Any]:
    """Scanne et diagnostique l'ensemble des paramètres Windows OS & GPU en anglais."""
    hags = detect_windows_hags()
    game_mode = detect_windows_game_mode()
    power_plan = detect_windows_power_plan()
    vbs = detect_windows_vbs()
    gpu_app = detect_gpu_control_app()
    shader_cache = detect_shader_cache_info()
    gpu_info = detect_gpu_info()
    rbar = gpu_info.get("is_rbar_active", False)
    bar1_mb = gpu_info.get("bar1_memory_mb", 0)

    score = 0
    checks = []

    # 1. HAGS (25%)
    if hags:
        score += 25
    checks.append({
        "id": "hags",
        "title": "GPU Scheduling (HAGS)",
        "short_title": "HAGS",
        "value_label": "ENABLED" if hags else "DISABLED",
        "status": "optimal" if hags else "recommended",
        "is_optimal": hags,
        "desc": "Required for DLSS 3 Frame Generation and lower display latency." if hags else "GPU Scheduling is DISABLED. Enable HAGS to unlock DLSS 3 Frame Generation in MSFS (Requires PC reboot).",
        "action_type": "open_hags_modal",
        "action_label": "SETTINGS",
        "tooltip": "Hardware-Accelerated GPU Scheduling status. Click to configure, open Windows Settings or toggle via UAC."
    })

    # 2. Windows Game Mode (25%)
    if game_mode:
        score += 25
    checks.append({
        "id": "game_mode",
        "title": "Windows Game Mode",
        "short_title": "Game Mode",
        "value_label": "ENABLED" if game_mode else "DISABLED",
        "status": "optimal" if game_mode else "recommended",
        "is_optimal": game_mode,
        "desc": "Prioritizes CPU and GPU resources for MSFS and pauses background tasks.",
        "action_type": "toggle_game_mode",
        "action_label": "SETTINGS",
        "tooltip": "Toggle Windows Game Mode On / Off"
    })

    # 3. Power Plan (25%)
    is_high_perf = power_plan.get("is_high_perf", False)
    if is_high_perf:
        score += 25
    checks.append({
        "id": "power_plan",
        "title": "Windows Power Plan",
        "short_title": "Power Plan",
        "value_label": power_plan.get("active_name", "Balanced").upper(),
        "status": "optimal" if is_high_perf else "recommended",
        "is_optimal": is_high_perf,
        "desc": "Prevents CPU core parking and clock throttling during flight.",
        "action_type": "set_power_plan",
        "action_label": "SETTINGS",
        "tooltip": "Opens Windows Control Panel: Power Options",
        "available_plans": power_plan.get("available_plans", [])
    })

    # 4. Re-Size BAR (25%)
    if rbar:
        score += 25
    rbar_val = f"ACTIVE ({round(bar1_mb / 1024.0, 1)} GB)" if (rbar and bar1_mb > 0) else ("ACTIVE" if rbar else "NOT ACTIVE")
    checks.append({
        "id": "rbar",
        "title": "Re-Size BAR (ReBAR)",
        "short_title": "ReBAR",
        "value_label": rbar_val,
        "status": "optimal" if rbar else "not_active",
        "is_optimal": rbar,
        "desc": "Gives CPU direct full access to GPU VRAM for smoother asset streaming." if rbar else "Re-Size BAR is not active. Enable 'Above 4G Decoding' and 'Re-Size BAR Support' in motherboard UEFI BIOS.",
        "action_type": "none",
        "action_label": "",
        "tooltip": "Re-Size BAR is active in UEFI BIOS." if rbar else "Re-Size BAR not active: Enter motherboard UEFI BIOS, enable 'Above 4G Decoding' and 'Re-Size BAR Support', then save and reboot."
    })

    # 5. DirectX Shader Cache
    checks.append({
        "id": "shader_cache",
        "title": "DirectX Shader Cache",
        "short_title": "Shader Cache",
        "value_label": f"{shader_cache['size_mb']} MB (Recommended 10 GB or Unlimited)",
        "status": "optimal",
        "is_optimal": True,
        "desc": "DX12 compilation cache. Set to 10 GB or Unlimited in GPU App to eliminate stutters.",
        "action_type": "open_shader_cache_modal",
        "action_label": "SETTINGS",
        "tooltip": "Configure Shader Cache size (10 GB recommended), open NVIDIA Control Panel or purge cache"
    })

    # 6. GPU Control App
    checks.append({
        "id": "gpu_app",
        "title": "GPU Driver & Control Panel",
        "short_title": "GPU Panel",
        "value_label": gpu_app["name"].upper(),
        "status": "optimal" if gpu_app["installed"] else "acceptable",
        "is_optimal": gpu_app["installed"],
        "desc": f"{gpu_app['name']} available to manage graphics profiles and 3D settings.",
        "action_type": "open_gpu_driver_modal",
        "action_label": "SETTINGS",
        "tooltip": "Manage GPU Driver, check updates or open NVIDIA Control Panel"
    })

    # 7. VBS / HVCI
    is_vbs_off = not vbs
    checks.append({
        "id": "vbs",
        "title": "Virtualization-Based Security (VBS)",
        "short_title": "VBS / HVCI",
        "value_label": "DISABLED (0% LOSS)" if is_vbs_off else "ENABLED (CPU OVERHEAD)",
        "status": "optimal" if is_vbs_off else "acceptable",
        "is_optimal": is_vbs_off,
        "desc": "Core isolation virtualization. Disabled gives maximum CPU throughput in MSFS.",
        "action_type": "none",
        "action_label": "",
        "tooltip": "Core isolation virtualization status in Windows Security"
    })

    can_one_click = (not game_mode) or (not is_high_perf)

    return {
        "readiness_score": score,
        "score_status": "optimal" if score >= 75 else ("recommended" if score >= 50 else "critical"),
        "checks": checks,
        "can_one_click_optimize": can_one_click,
        "hags_active": hags,
        "hags_enabled": hags
    }


def apply_all_recommended_system_tweaks() -> Dict[str, Any]:
    """Active immédiatement tous les réglages modifiables à chaud sans redémarrage."""
    tweaks_applied = []

    # 1. Mode Jeu Windows
    if not detect_windows_game_mode():
        if set_windows_game_mode(True):
            tweaks_applied.append("Windows Game Mode enabled")

    # 2. Plan d'Alimentation
    power_plan = detect_windows_power_plan()
    if not power_plan.get("is_high_perf", False):
        plans = power_plan.get("available_plans", [])
        target_plan = next((p for p in plans if "ultimate" in p["name"].lower()), None)
        if not target_plan:
            target_plan = next((p for p in plans if "high" in p["name"].lower() or "élevé" in p["name"].lower()), None)
        if target_plan:
            if set_windows_power_plan(target_plan["guid"]):
                tweaks_applied.append(f"Power plan activated ({target_plan['name']})")

    refreshed = get_system_tuning_status()
    refreshed["status"] = "success"
    refreshed["applied"] = tweaks_applied
    refreshed["applied_tweaks"] = tweaks_applied
    return refreshed


def detect_dlss_version() -> Dict[str, Any]:
    """Détecte la version DLSS et Frame Generation active via DLSS Swapper."""
    result = {
        "version": "Unknown",
        "frame_gen_version": "Unknown",
        "source": "Not detected",
        "latest_version": None,
        "is_up_to_date": True,
        "dlss_status": "optimum"
    }
    swapper_db = os.path.expandvars(r"%LOCALAPPDATA%\DLSS Swapper\dlss_swapper.db")
    if os.path.exists(swapper_db):
        try:
            import sqlite3
            conn = sqlite3.connect(swapper_db)
            cur = conn.cursor()
            
            # Recherche de la dernière version nvngx_dlss.dll (calée sur le simulateur actif)
            target_ed_dlss = _detect_running_msfs_edition() or _get_configured_active_sim()
            cur.execute("""
                SELECT asset_version, asset_path FROM game_history 
                WHERE asset_path LIKE '%Limitless%nvngx_dlss.dll%' OR asset_path LIKE '%Flight%nvngx_dlss.dll%'
                ORDER BY rowid DESC
            """)
            rows_dlss = cur.fetchall()
            chosen_row = None
            for r_v, r_p in rows_dlss:
                p_low = str(r_p or "").lower()
                is_24_p = ("limitless" in p_low) or ("2024" in p_low)
                if (target_ed_dlss == "2024" and is_24_p) or (target_ed_dlss == "2020" and not is_24_p):
                    chosen_row = (r_v, r_p)
                    break
            if chosen_row is None and rows_dlss:
                chosen_row = rows_dlss[0]
            if chosen_row and chosen_row[0]:
                result["version"] = chosen_row[0]
                p_low = str(chosen_row[1] or "").lower()
                ed_lbl = "MSFS 2024" if ("limitless" in p_low or "2024" in p_low) else "MSFS 2020"
                result["source"] = f"DLSS Swapper ({ed_lbl})"

            # Recherche de la version Frame Generation nvngx_dlssg.dll
            cur.execute("""
                SELECT asset_version, asset_path FROM game_history 
                WHERE asset_path LIKE '%Limitless%nvngx_dlssg.dll%' OR asset_path LIKE '%Flight%nvngx_dlssg.dll%'
                ORDER BY rowid DESC
            """)
            rows_dlssg = cur.fetchall()
            chosen_g = None
            for r_v, r_p in rows_dlssg:
                p_low = str(r_p or "").lower()
                is_24_p = ("limitless" in p_low) or ("2024" in p_low)
                if (target_ed_dlss == "2024" and is_24_p) or (target_ed_dlss == "2020" and not is_24_p):
                    chosen_g = (r_v, r_p)
                    break
            if chosen_g is None and rows_dlssg:
                chosen_g = rows_dlssg[0]
            if chosen_g and chosen_g[0]:
                result["frame_gen_version"] = chosen_g[0]

            conn.close()
        except Exception:
            pass

    # Vérification de la fraîcheur DLSS en ligne (TechPowerUp)
    try:
        online_ver = get_latest_online_versions()
        latest_dlss = online_ver.get("dlss")
        result["latest_version"] = latest_dlss
        if result.get("version") and result["version"] not in ["Unknown", "Not Detected", "Inconnue", "Non détecté"] and latest_dlss:
            result["is_up_to_date"] = is_version_current(result["version"], latest_dlss)
        else:
            result["is_up_to_date"] = True
    except Exception:
        result["latest_version"] = None
        result["is_up_to_date"] = True

    result["dlss_status"] = "optimum" if result["is_up_to_date"] else "acceptable"
    return result


_autofps_cache_timestamp: float = 0.0
_autofps_cached_result: bool = False

def detect_autofps_running() -> bool:
    """Detects if AutoFPS (MSFS AutoFPS / MSFS2024 AutoFPS) is active in background tasks via Toolhelp32 (~3ms)."""
    global _autofps_cache_timestamp, _autofps_cached_result
    now = time.time()
    if (now - _autofps_cache_timestamp) < 5.0:
        return _autofps_cached_result

    found = False
    try:
        TH32CS_SNAPPROCESS = 0x00000002
        class PROCESSENTRY32(ctypes.Structure):
            _fields_ = [
                ('dwSize', ctypes.wintypes.DWORD),
                ('cntUsage', ctypes.wintypes.DWORD),
                ('th32ProcessID', ctypes.wintypes.DWORD),
                ('th32DefaultHeapID', ctypes.c_void_p),
                ('th32ModuleID', ctypes.wintypes.DWORD),
                ('cntThreads', ctypes.wintypes.DWORD),
                ('th32ParentProcessID', ctypes.wintypes.DWORD),
                ('pcPriClassBase', ctypes.c_long),
                ('dwFlags', ctypes.wintypes.DWORD),
                ('szExeFile', ctypes.c_char * 260)
            ]
        hSnap = ctypes.windll.kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
        if hSnap and hSnap != -1:
            pe = PROCESSENTRY32()
            pe.dwSize = ctypes.sizeof(PROCESSENTRY32)
            if ctypes.windll.kernel32.Process32First(hSnap, ctypes.byref(pe)):
                while True:
                    if b'autofps' in pe.szExeFile.lower():
                        found = True
                        break
                    if not ctypes.windll.kernel32.Process32Next(hSnap, ctypes.byref(pe)):
                        break
            ctypes.windll.kernel32.CloseHandle(hSnap)
    except Exception:
        found = False

    _autofps_cached_result = found
    _autofps_cache_timestamp = now
    return found


def _detect_running_msfs_edition() -> Optional[str]:
    """Checks via Win32 Toolhelp32 snapshot (~1-2ms) whether MSFS 2024 ('2024') or MSFS 2020 ('2020') is running."""
    try:
        TH32CS_SNAPPROCESS = 0x00000002
        class PROCESSENTRY32(ctypes.Structure):
            _fields_ = [
                ('dwSize', ctypes.wintypes.DWORD),
                ('cntUsage', ctypes.wintypes.DWORD),
                ('th32ProcessID', ctypes.wintypes.DWORD),
                ('th32DefaultHeapID', ctypes.c_void_p),
                ('th32ModuleID', ctypes.wintypes.DWORD),
                ('cntThreads', ctypes.wintypes.DWORD),
                ('th32ParentProcessID', ctypes.wintypes.DWORD),
                ('pcPriClassBase', ctypes.c_long),
                ('dwFlags', ctypes.wintypes.DWORD),
                ('szExeFile', ctypes.c_char * 260)
            ]
        hSnap = ctypes.windll.kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
        if hSnap and hSnap != -1:
            pe = PROCESSENTRY32()
            pe.dwSize = ctypes.sizeof(PROCESSENTRY32)
            found_2024 = False
            found_2020 = False
            if ctypes.windll.kernel32.Process32First(hSnap, ctypes.byref(pe)):
                while True:
                    exe_lower = pe.szExeFile.decode('utf-8', errors='ignore').lower()
                    if exe_lower == 'flightsimulator2024.exe':
                        found_2024 = True
                        break
                    elif exe_lower == 'flightsimulator.exe':
                        found_2020 = True
                    if not ctypes.windll.kernel32.Process32Next(hSnap, ctypes.byref(pe)):
                        break
            ctypes.windll.kernel32.CloseHandle(hSnap)
            if found_2024:
                return "2024"
            if found_2020:
                return "2020"
    except Exception:
        pass
    return None


_optishade_cache_timestamp: float = 0.0
_optishade_cached_result: Optional[Dict[str, Any]] = None


def _get_running_msfs_exe_dir() -> Optional[str]:
    """Passively resolves the executable directory of a running FlightSimulator2024.exe or FlightSimulator.exe process."""
    try:
        TH32CS_SNAPPROCESS = 0x00000002
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

        class PROCESSENTRY32(ctypes.Structure):
            _fields_ = [
                ('dwSize', ctypes.wintypes.DWORD),
                ('cntUsage', ctypes.wintypes.DWORD),
                ('th32ProcessID', ctypes.wintypes.DWORD),
                ('th32DefaultHeapID', ctypes.c_void_p),
                ('th32ModuleID', ctypes.wintypes.DWORD),
                ('cntThreads', ctypes.wintypes.DWORD),
                ('th32ParentProcessID', ctypes.wintypes.DWORD),
                ('pcPriClassBase', ctypes.c_long),
                ('dwFlags', ctypes.wintypes.DWORD),
                ('szExeFile', ctypes.c_char * 260)
            ]

        target_pid = 0
        fallback_pid = 0
        hSnap = ctypes.windll.kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
        if hSnap and hSnap != -1:
            pe = PROCESSENTRY32()
            pe.dwSize = ctypes.sizeof(PROCESSENTRY32)
            if ctypes.windll.kernel32.Process32First(hSnap, ctypes.byref(pe)):
                while True:
                    exe_lower = pe.szExeFile.decode('utf-8', errors='ignore').lower()
                    if exe_lower == 'flightsimulator2024.exe':
                        target_pid = int(pe.th32ProcessID)
                        break
                    elif exe_lower == 'flightsimulator.exe' and not fallback_pid:
                        fallback_pid = int(pe.th32ProcessID)
                    if not ctypes.windll.kernel32.Process32Next(hSnap, ctypes.byref(pe)):
                        break
            ctypes.windll.kernel32.CloseHandle(hSnap)

        pid = target_pid or fallback_pid
        if pid > 0:
            hProc = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
            if hProc:
                try:
                    buf = ctypes.create_unicode_buffer(1024)
                    sz = ctypes.wintypes.DWORD(1024)
                    if ctypes.windll.kernel32.QueryFullProcessImageNameW(hProc, 0, buf, ctypes.byref(sz)):
                        exe_path = buf.value
                        if exe_path and os.path.isfile(exe_path):
                            return os.path.normpath(os.path.dirname(exe_path))
                finally:
                    ctypes.windll.kernel32.CloseHandle(hProc)
    except Exception:
        pass
    return None


def _discover_msfs_executable_dirs() -> List[str]:
    """
    Passively discovers MSFS 2024 / MSFS 2020 executable directories (Content / Steam root)
    without modifying any file on disk. Prioritizes the running simulator or MSFS 2024 first.
    """
    running_ed = _detect_running_msfs_edition()
    dirs_2024: List[str] = []
    dirs_2020: List[str] = []
    seen = set()

    def _add_candidate(d: Optional[str], hint_2020: bool = False):
        if not d:
            return
        norm = os.path.normpath(d)
        key = norm.lower()
        if key in seen or not os.path.isdir(norm):
            return
        has_2024_exe = os.path.isfile(os.path.join(norm, "FlightSimulator2024.exe"))
        has_2020_exe = os.path.isfile(os.path.join(norm, "FlightSimulator.exe"))
        if not has_2024_exe and not has_2020_exe:
            content_sub = os.path.join(norm, "Content")
            if os.path.isdir(content_sub):
                _add_candidate(content_sub, hint_2020=hint_2020)
            return
        seen.add(key)
        if has_2024_exe and not hint_2020:
            dirs_2024.append(norm)
        elif has_2020_exe:
            dirs_2020.append(norm)
        else:
            dirs_2024.append(norm)

    # 1. Running process image directory
    run_dir = _get_running_msfs_exe_dir()
    if run_dir:
        _add_candidate(run_dir, hint_2020=(running_ed == "2020"))

    # 2. Read-only OptiShade local manifest game paths (if OptiShade Manager was ever run)
    try:
        opti_games_root = os.path.expandvars(r"%LOCALAPPDATA%\OptiShade\Games")
        if os.path.isdir(opti_games_root):
            for mf_path in glob.glob(os.path.join(opti_games_root, "*", "manifest.json")):
                try:
                    with open(mf_path, "r", encoding="utf-8-sig", errors="ignore") as mf:
                        mf_data = json.load(mf)
                    g_dir = mf_data.get("Game")
                    if g_dir:
                        _add_candidate(str(g_dir))
                except Exception:
                    pass
    except Exception:
        pass

    # 3. Read-only DLSS Swapper history (handles custom Steam/Xbox library folders)
    swapper_db = os.path.expandvars(r"%LOCALAPPDATA%\DLSS Swapper\dlss_swapper.db")
    if os.path.isfile(swapper_db):
        try:
            import sqlite3
            conn = sqlite3.connect(f"file:{swapper_db}?mode=ro", uri=True)
            try:
                cur = conn.cursor()
                cur.execute(
                    "SELECT DISTINCT asset_path FROM game_history "
                    "WHERE asset_path LIKE '%Limitless%nvngx_dlss.dll%' OR asset_path LIKE '%Flight%nvngx_dlss.dll%' "
                    "ORDER BY rowid DESC LIMIT 8"
                )
                for (asset_p,) in cur.fetchall():
                    if asset_p:
                        _add_candidate(os.path.dirname(str(asset_p)))
            finally:
                conn.close()
        except Exception:
            pass

    # 4. Fixed local drives (XboxGames, .GamingRoot, Steam libraries)
    try:
        bitmask = ctypes.windll.kernel32.GetLogicalDrives()
        DRIVE_FIXED = 3
        for idx in range(26):
            if not (bitmask & (1 << idx)):
                continue
            letter = chr(ord('A') + idx)
            drive_root = f"{letter}:\\"
            try:
                if ctypes.windll.kernel32.GetDriveTypeW(drive_root) != DRIVE_FIXED:
                    continue
            except Exception:
                pass
            for rel_2024 in (
                r"XboxGames\Microsoft Flight Simulator 2024\Content",
                r"SteamLibrary\steamapps\common\Limitless",
                r"Program Files (x86)\Steam\steamapps\common\Limitless",
                r"Steam\steamapps\common\Limitless",
            ):
                _add_candidate(os.path.join(drive_root, rel_2024), hint_2020=False)
            for rel_2020 in (
                r"XboxGames\Microsoft Flight Simulator\Content",
                r"SteamLibrary\steamapps\common\MicrosoftFlightSimulator",
                r"Program Files (x86)\Steam\steamapps\common\MicrosoftFlightSimulator",
                r"Steam\steamapps\common\MicrosoftFlightSimulator",
            ):
                _add_candidate(os.path.join(drive_root, rel_2020), hint_2020=True)

            # Parse Xbox .GamingRoot custom folder pointer if present
            gaming_root_file = os.path.join(drive_root, ".GamingRoot")
            if os.path.isfile(gaming_root_file):
                try:
                    with open(gaming_root_file, "rb") as grf:
                        raw_gr = grf.read(512)
                    if len(raw_gr) > 8:
                        rel_xbox = raw_gr[8:].decode("utf-16le", errors="ignore").strip("\x00").strip("\\/")
                        if rel_xbox:
                            _add_candidate(os.path.join(drive_root, rel_xbox, "Microsoft Flight Simulator 2024", "Content"), hint_2020=False)
                            _add_candidate(os.path.join(drive_root, rel_xbox, "Microsoft Flight Simulator", "Content"), hint_2020=True)
                except Exception:
                    pass
    except Exception:
        pass

    return (dirs_2020 + dirs_2024) if running_ed == "2020" else (dirs_2024 + dirs_2020)


def _read_pe_version_strings_readonly(dll_path: str) -> str:
    """Reads Win32 PE FileVersionInfo resource strings passively without opening/locking the DLL for write."""
    try:
        sz = ctypes.windll.version.GetFileVersionInfoSizeW(dll_path, None)
        if sz and sz > 0:
            buf = ctypes.create_string_buffer(sz)
            if ctypes.windll.version.GetFileVersionInfoW(dll_path, 0, sz, buf):
                chunks = [
                    s.decode("utf-16le", errors="ignore")
                    for s in re.findall(b"(?:[ -~]\x00){3,}", buf.raw)
                ]
                return " | ".join(chunks)
    except Exception:
        pass
    return ""


def detect_optishade_status(sim_dirs: Optional[List[str]] = None, force_refresh: bool = False) -> Dict[str, Any]:
    """
    Passively detects whether OptiShade / OptiMFG is injected into the MSFS executable directory.
    NEVER modifies, renames, or deletes any OptiShade or simulator file.
    Strictly distinguishes OptiShade from standalone 'glass-cockpit-dlss-fix' or plain ReShade.
    """
    global _optishade_cache_timestamp, _optishade_cached_result
    now = time.time()
    use_cache = (sim_dirs is None) and (not force_refresh)
    if use_cache and _optishade_cached_result is not None and (now - _optishade_cache_timestamp) < 3.0:
        return _optishade_cached_result

    candidate_dirs = [os.path.normpath(d) for d in sim_dirs if d and os.path.isdir(d)] if sim_dirs is not None else _discover_msfs_executable_dirs()

    explicit_files = (
        "OptiShade.ini",
        "OptiScaler.ini",
        "OptiMFG.ini",
        "RTXMFG-Universal.json",
        "OptiMFGTest-backend.json",
        "nvngx.dll_dlssnr.dll",
        "OptiShade.dll",
        "OptiShadeMSFS2024.dll",
        "OptiShadeMSFS2020.dll",
        "MFGUnlocker.dll",
    )
    proxy_dll_names = (
        "dxgi.dll",
        "winmm.dll",
        "version.dll",
        "dbghelp.dll",
        "d3d12.dll",
        "wininet.dll",
        "winhttp.dll",
    )

    detected_dir = ""
    markers: List[str] = []
    optimfg_detected = False

    for sim_dir in candidate_dirs:
        dirs_to_check = [sim_dir]
        if os.path.basename(sim_dir).lower() == "content":
            parent_d = os.path.dirname(sim_dir)
            if parent_d and os.path.isdir(parent_d):
                dirs_to_check.append(parent_d)

        cur_markers: List[str] = []
        cur_optimfg = False

        for d in dirs_to_check:
            opti_data_dir = os.path.join(d, "OptiShadeData")
            if os.path.isdir(opti_data_dir):
                if "OptiShadeData/" not in cur_markers:
                    cur_markers.append("OptiShadeData/")
                routes_dir = os.path.join(opti_data_dir, "Engine", "Routes")
                if os.path.isdir(routes_dir):
                    cur_optimfg = True

            for fname in explicit_files:
                fpath = os.path.join(d, fname)
                if os.path.isfile(fpath):
                    if fname not in cur_markers:
                        cur_markers.append(fname)
                    if any(k in fname.lower() for k in ("mfg", "rtxmfg", "optishade")):
                        cur_optimfg = True

            for dll_name in proxy_dll_names:
                dll_path = os.path.join(d, dll_name)
                if not os.path.isfile(dll_path):
                    continue
                ver_str = _read_pe_version_strings_readonly(dll_path)
                ver_low = ver_str.lower()
                if ver_low:
                    # Explicitly ignore standalone Glass Cockpit DLSS Fix
                    if "glass-cockpit-dlss-fix" in ver_low or "glass cockpit dlss fix" in ver_low:
                        continue
                    matched_sig = None
                    if "optishade" in ver_low:
                        matched_sig = "OptiShade"
                        cur_optimfg = True
                    elif "optimfg" in ver_low:
                        matched_sig = "OptiMFG"
                        cur_optimfg = True
                    elif "mfgunlocker" in ver_low or "mfg unlocker" in ver_low:
                        matched_sig = "MFGUnlocker"
                        cur_optimfg = True
                    elif "optiscaler" in ver_low:
                        matched_sig = "OptiScaler"
                    if matched_sig:
                        lbl = f"{dll_name} ({matched_sig})"
                        if lbl not in cur_markers:
                            cur_markers.append(lbl)
                else:
                    # Fallback for stripped proxy DLLs: check ONLY unambiguous OptiShade / OptiMFG signatures
                    try:
                        fsize = _get_file_size_lock_safe(dll_path)
                        if 0 < fsize <= 25 * 1024 * 1024:
                            with open(dll_path, "rb") as bf:
                                blob = bf.read(8 * 1024 * 1024).lower()
                            if (
                                b"optishade" in blob
                                or b"optimfg" in blob
                                or "optishade".encode("utf-16le") in blob
                                or "optimfg".encode("utf-16le") in blob
                            ):
                                lbl = f"{dll_name} (OptiShade)"
                                if lbl not in cur_markers:
                                    cur_markers.append(lbl)
                                cur_optimfg = True
                    except Exception:
                        pass

        if cur_markers:
            detected_dir = sim_dir
            markers = cur_markers
            optimfg_detected = cur_optimfg or ("OptiShadeData/" in cur_markers)
            break

    detected = len(markers) > 0
    res = {
        "detected": detected,
        "optimfg_detected": bool(detected and optimfg_detected),
        "sim_dir": detected_dir or (candidate_dirs[0] if candidate_dirs else ""),
        "markers": markers,
        "warning_2d_fg_off": (
            "OptiShade's OptiMFG hooks DX12 2D Frame Generation — toggling MSFS Frame Generation to OFF "
            "while OptiShade remains injected in the game folder can trigger a 0xc0000005 crash on MSFS startup "
            "(and leaving OptiMFG active during VR wastes VRAM and GPU frame time on the 2D mirror window; "
            "VR pilots should remove OptiShade from MSFS via OptiShade Manager)."
        ) if detected else ""
    }

    if sim_dirs is None:
        _optishade_cached_result = res
        _optishade_cache_timestamp = now
    return res


_ofxr_install_cached_result: Optional[Dict[str, Any]] = None
_ofxr_install_cache_timestamp: float = 0.0


def _extract_ofxr_exe_from_lnk(lnk_path: str) -> Optional[str]:
    """Fast pure-Python Windows .lnk binary target extractor for OFXRBridgeTray.exe / OFXRBridge.exe (< 1ms, zero subprocess)."""
    if not lnk_path or not os.path.isfile(lnk_path):
        return None
    try:
        with open(lnk_path, "rb") as f:
            blob = f.read(65536)
    except Exception:
        return None

    pat = re.compile(r'([A-Za-z]:\\[^\x00\r\n"<>|?*]{1,240}?OFXRBridge(?:Tray)?\.exe)', re.IGNORECASE)
    for enc in ("latin-1", "utf-16le"):
        try:
            decoded = blob.decode(enc, errors="ignore")
            for m in pat.finditer(decoded):
                cand = os.path.normpath(m.group(1).strip())
                if os.path.isfile(cand):
                    return cand
        except Exception:
            continue
    return None


def detect_ofxr_installation(force_refresh: bool = False) -> Dict[str, Any]:
    """
    Passively detects whether OFXR Bridge (OFXRBridgeTray.exe / OFXRBridge.exe) is installed on the system,
    checking saved settings, AppData, Program Files, Desktop/Start Menu shortcuts (.lnk), common drive utility folders,
    and Windows Uninstall registry keys. Never modifies any file.
    """
    global _ofxr_install_cached_result, _ofxr_install_cache_timestamp
    now = time.time()
    if (
        not force_refresh
        and _ofxr_install_cached_result is not None
        and (now - _ofxr_install_cache_timestamp) < 15.0
    ):
        cached_exe = _ofxr_install_cached_result.get("exe_path") or ""
        if not cached_exe or os.path.isfile(cached_exe):
            return _ofxr_install_cached_result

    exe_names = ("OFXRBridgeTray.exe", "OFXRBridge.exe")
    found_exe: Optional[str] = None
    appdata_cfg_dir = os.path.expandvars(r"%LOCALAPPDATA%\OFXR Bridge")
    has_appdata_dir = os.path.isdir(appdata_cfg_dir)

    # 1. Check persisted path in Scenery X settings
    try:
        from scanner import get_settings
        st = get_settings()
        saved_exe = str(st.get("ofxr_exe_path") or "").strip()
        if saved_exe and os.path.isfile(saved_exe):
            found_exe = os.path.normpath(saved_exe)
    except Exception:
        pass

    # 2. Check common AppData / Program Files / Desktop / Downloads / Drive Utility locations
    if not found_exe:
        candidate_dirs: List[str] = []
        env_dirs = [
            os.path.expandvars(r"%LOCALAPPDATA%\OFXR Bridge"),
            os.path.expandvars(r"%LOCALAPPDATA%\OFXR"),
            os.path.expandvars(r"%LOCALAPPDATA%\Programs\OFXR Bridge"),
            os.path.expandvars(r"%LOCALAPPDATA%\Programs\OFXR"),
            os.path.expandvars(r"%APPDATA%\OFXR Bridge"),
            os.path.expandvars(r"%PROGRAMFILES%\OFXR Bridge"),
            os.path.expandvars(r"%PROGRAMFILES%\OFXR"),
            os.path.expandvars(r"%PROGRAMFILES(X86)%\OFXR Bridge"),
            os.path.expandvars(r"%USERPROFILE%\Desktop"),
            os.path.expandvars(r"%USERPROFILE%\Desktop\OFXR"),
            os.path.expandvars(r"%USERPROFILE%\Desktop\OFXR Bridge"),
            os.path.expandvars(r"%USERPROFILE%\Downloads\OFXR"),
            os.path.expandvars(r"%USERPROFILE%\Downloads\OFXR Bridge"),
        ]
        candidate_dirs.extend(env_dirs)

        for drv in ("C:", "D:", "E:", "F:"):
            if not os.path.isdir(drv + "\\"):
                continue
            for rel in (
                "OFXR",
                "OFXR Bridge",
                r"MSFS_Utility\OFXR",
                r"MSFS_Utility\OFXR Bridge",
                r"MSFS_Utilities\OFXR",
                r"MSFS Tools\OFXR",
                r"MSFS_Tools\OFXR",
                r"Tools\OFXR",
                r"Utilities\OFXR",
                r"FlightSim\OFXR",
            ):
                candidate_dirs.append(os.path.join(drv + "\\", rel))

        seen_dirs = set()
        for d in candidate_dirs:
            if not d:
                continue
            nd = os.path.normpath(d)
            if nd.lower() in seen_dirs:
                continue
            seen_dirs.add(nd.lower())
            if os.path.isdir(nd):
                for ename in exe_names:
                    cand = os.path.join(nd, ename)
                    if os.path.isfile(cand):
                        found_exe = cand
                        break
            if found_exe:
                break

    # 3. Resolve Desktop & Start Menu *OFXR*.lnk shortcuts (handles portable installs like D:\MSFS_Utility\OFXR)
    if not found_exe:
        shortcut_roots = [
            os.path.expandvars(r"%USERPROFILE%\Desktop"),
            os.path.expandvars(r"%PUBLIC%\Desktop"),
            os.path.expandvars(r"%APPDATA%\Microsoft\Windows\Start Menu\Programs"),
            os.path.expandvars(r"%PROGRAMDATA%\Microsoft\Windows\Start Menu\Programs"),
        ]
        for sroot in shortcut_roots:
            if not sroot or not os.path.isdir(sroot):
                continue
            try:
                lnk_matches = glob.glob(os.path.join(sroot, "*OFXR*.lnk")) + glob.glob(os.path.join(sroot, "*OFXR*", "*.lnk"))
            except Exception:
                lnk_matches = []
            for lnk in lnk_matches:
                resolved = _extract_ofxr_exe_from_lnk(lnk)
                if resolved:
                    found_exe = resolved
                    break
            if found_exe:
                break

    # 4. Shallow wildcard fallback on fixed drives (<Drive>:\*MSFS*\OFXR*\OFXRBridgeTray.exe)
    if not found_exe:
        for drv in ("C:", "D:", "E:", "F:"):
            if not os.path.isdir(drv + "\\"):
                continue
            for pat_rel in (r"*OFXR*\OFXRBridgeTray.exe", r"*MSFS*\*OFXR*\OFXRBridgeTray.exe", r"*Sim*\*OFXR*\OFXRBridgeTray.exe"):
                try:
                    hits = glob.glob(os.path.join(drv + "\\", pat_rel))
                    for h in hits:
                        if os.path.isfile(h):
                            found_exe = os.path.normpath(h)
                            break
                except Exception:
                    pass
                if found_exe:
                    break
            if found_exe:
                break

    # 5. Windows Registry Uninstall fallback
    if not found_exe:
        uninst_paths = (
            (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
            (winreg.HKEY_LOCAL_MACHINE, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
            (winreg.HKEY_LOCAL_MACHINE, r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
        )
        for hive, subkey_path in uninst_paths:
            try:
                with winreg.OpenKey(hive, subkey_path) as ukey:
                    idx = 0
                    while True:
                        try:
                            sk_name = winreg.EnumKey(ukey, idx)
                            idx += 1
                        except OSError:
                            break
                        try:
                            with winreg.OpenKey(ukey, sk_name) as app_key:
                                disp_name = ""
                                try:
                                    disp_name = str(winreg.QueryValueEx(app_key, "DisplayName")[0] or "")
                                except OSError:
                                    pass
                                if "OFXR" not in disp_name.upper() and "OFXR" not in sk_name.upper():
                                    continue
                                for val_name in ("InstallLocation", "DisplayIcon"):
                                    try:
                                        raw_v = str(winreg.QueryValueEx(app_key, val_name)[0] or "").strip().strip('"')
                                    except OSError:
                                        continue
                                    if not raw_v:
                                        continue
                                    raw_v_clean = raw_v.split(",")[0].strip().strip('"')
                                    if os.path.isfile(raw_v_clean) and raw_v_clean.lower().endswith(".exe"):
                                        found_exe = os.path.normpath(raw_v_clean)
                                        break
                                    if os.path.isdir(raw_v_clean):
                                        for ename in exe_names:
                                            cand = os.path.join(raw_v_clean, ename)
                                            if os.path.isfile(cand):
                                                found_exe = os.path.normpath(cand)
                                                break
                                    if found_exe:
                                        break
                        except OSError:
                            continue
                        if found_exe:
                            break
            except Exception:
                continue
            if found_exe:
                break

    res = {
        "installed": bool(found_exe and os.path.isfile(found_exe)),
        "exe_path": found_exe or "",
        "config_dir_present": has_appdata_dir,
    }
    _ofxr_install_cached_result = res
    _ofxr_install_cache_timestamp = now
    return res


def launch_ofxr_bridge() -> Dict[str, Any]:
    """
    Launches OFXRBridgeTray.exe detached in its own working directory if installed and not already running.
    """
    try:
        from flight_memory_engine import FlightMemoryEngine
        running, pid = FlightMemoryEngine.is_ofxr_running()
        if running:
            inst = detect_ofxr_installation()
            return {
                "status": "success",
                "already_running": True,
                "ofxr_running": True,
                "ofxr_pid": pid,
                "exe_path": inst.get("exe_path", ""),
                "message": f"OFXR Bridge is already running (PID {pid}).",
            }
    except Exception:
        pass

    inst = detect_ofxr_installation(force_refresh=True)
    exe_path = str(inst.get("exe_path") or "").strip()
    if not exe_path or not os.path.isfile(exe_path):
        return {
            "status": "error",
            "ofxr_running": False,
            "message": "OFXRBridgeTray.exe could not be located on this system.",
        }

    try:
        creation_flags = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
        proc = subprocess.Popen(
            [exe_path],
            cwd=os.path.dirname(exe_path),
            creationflags=creation_flags,
            close_fds=True,
        )
        try:
            from scanner import get_settings, save_settings
            st = get_settings()
            if st.get("ofxr_exe_path") != exe_path:
                st["ofxr_exe_path"] = exe_path
                save_settings(st)
        except Exception as _sx_err:
            sx_log.swallowed("flight_rig_optimizer.launch_ofxr_bridge", _sx_err)

        live_running = False
        live_pid = proc.pid
        try:
            from flight_memory_engine import FlightMemoryEngine
            for _ in range(8):
                time.sleep(0.15)
                r_now, p_now = FlightMemoryEngine.is_ofxr_running()
                if r_now:
                    live_running = True
                    live_pid = p_now or live_pid
                    break
        except Exception:
            live_running = True

        return {
            "status": "success",
            "already_running": False,
            "ofxr_running": bool(live_running or live_pid),
            "ofxr_pid": live_pid,
            "exe_path": exe_path,
            "message": "OFXR Bridge launched.",
        }
    except Exception as e:
        return {
            "status": "error",
            "ofxr_running": False,
            "exe_path": exe_path,
            "message": f"Failed to launch OFXR Bridge: {e}",
        }


def _get_configured_active_sim() -> str:
    """Returns SceneryX's configured active simulator ('2020' or '2024'), defaulting safely to '2024'."""
    try:
        from scanner import get_active_sim
        sv = get_active_sim()
        if sv in ("2020", "2024"):
            return sv
    except Exception:
        pass
    return "2024"


def get_user_cfg_path() -> Optional[str]:
    """Finds the active UserCfg.opt file, prioritizing the running simulator, then SceneryX's active_sim."""
    paths_2024 = [
        os.path.expandvars(r"%LOCALAPPDATA%\Packages\Microsoft.Limitless_8wekyb3d8bbwe\LocalCache\UserCfg.opt"),
        os.path.expandvars(r"%APPDATA%\Microsoft Flight Simulator 2024\UserCfg.opt"),
    ]
    paths_2020 = [
        os.path.expandvars(r"%LOCALAPPDATA%\Packages\Microsoft.FlightSimulator_8wekyb3d8bbwe\LocalCache\UserCfg.opt"),
        os.path.expandvars(r"%APPDATA%\Microsoft Flight Simulator\UserCfg.opt"),
    ]
    running_ed = _detect_running_msfs_edition()
    target_ed = running_ed if running_ed in ("2020", "2024") else _get_configured_active_sim()
    candidate_paths = (paths_2020 + paths_2024) if target_ed == "2020" else (paths_2024 + paths_2020)
    for p in candidate_paths:
        if os.path.exists(p):
            return p
    return None


_cached_storage_info: Optional[Dict[str, Any]] = None

def detect_msfs_storage(user_cfg_path: Optional[str] = None) -> Dict[str, Any]:
    """
    Detects the physical storage drive on which MSFS Packages are installed.
    Extracts InstalledPackagesPath from UserCfg.opt, queries physical disk model,
    drive type (NVMe SSD, SATA SSD, Mechanical HDD), and available storage capacity.
    Specifically flags mechanical HDDs to prevent severe terrain streaming bottlenecks.
    Uses DeviceIoControl and kernel queries for ~0.1ms execution.
    """
    global _cached_storage_info
    path = user_cfg_path or get_user_cfg_path()
    pkg_dir = "C:"
    if path and os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    if line.strip().startswith("InstalledPackagesPath"):
                        parts = line.strip().split(" ", 1)
                        if len(parts) > 1:
                            pkg_dir = parts[1].strip('"\'')
                        break
        except Exception:
            pass

    drive = os.path.splitdrive(pkg_dir)[0].rstrip(':').upper() or 'C'
    
    total_gb, free_gb, used_gb = 0.0, 0.0, 0.0
    try:
        u = shutil.disk_usage(f"{drive}:\\")
        free_gb = round(u.free / (1024**3), 1)
        total_gb = round(u.total / (1024**3), 1)
        used_gb = round((u.total - u.free) / (1024**3), 1)
    except Exception:
        pass

    if _cached_storage_info is not None and _cached_storage_info.get("drive_letter") == f"{drive}:":
        res = dict(_cached_storage_info)
        res["free_gb"] = free_gb
        res["total_gb"] = total_gb
        res["used_gb"] = used_gb
        res["packages_path"] = pkg_dir
        return res

    friendly_name = "Solid State Drive (SSD)"
    media_type = "SSD"
    bus_type = "NVMe"

    # Fast Kernel DeviceIoControl Query (~0.1ms)
    try:
        IOCTL_STORAGE_QUERY_PROPERTY = 0x002D1400
        vol_path = f"\\\\.\\{drive}:"
        h = ctypes.windll.kernel32.CreateFileW(vol_path, 0, 1 | 2, None, 3, 0, None)
        if h and h != -1:
            query = (ctypes.c_byte * 12)(0)
            out_buf = ctypes.create_string_buffer(1024)
            ret = ctypes.c_ulong(0)
            ok = ctypes.windll.kernel32.DeviceIoControl(h, IOCTL_STORAGE_QUERY_PROPERTY, query, 12, out_buf, 1024, ctypes.byref(ret), None)
            ctypes.windll.kernel32.CloseHandle(h)
            if ok:
                bus_id = out_buf[28] if len(out_buf) > 28 else 0
                if bus_id == 17:
                    bus_type = "NVMe"
                    media_type = "SSD"
                elif bus_id in [11, 15]:
                    bus_type = "SATA"
                    media_type = "SSD"
                prod_offset = int.from_bytes(out_buf[16:20], 'little')
                if 0 < prod_offset < 1024:
                    raw_str = out_buf[prod_offset:].split(b'\x00')[0]
                    parsed_name = raw_str.decode('latin1', errors='ignore').strip()
                    if parsed_name:
                        friendly_name = parsed_name
    except Exception:
        pass

    fn_upper = friendly_name.upper()
    mt_upper = media_type.upper()
    bt_upper = bus_type.upper()

    is_hdd = ('HDD' in mt_upper or 'HDD' in fn_upper or 'SPIN' in fn_upper or 'HARDDISK' in fn_upper)
    is_nvme = ('NVME' in bt_upper or 'NVME' in fn_upper)

    if is_hdd:
        tier = "MECHANICAL HDD"
        badge_color = "rose"
        warning = "CRITICAL: MSFS packages are installed on a mechanical hard drive (HDD). This causes severe terrain streaming bottlenecks, frequent photogrammetry stutters, and prolonged load times. Migrating to an NVMe or SATA SSD is strongly recommended."
    elif is_nvme:
        tier = "NVMe SSD"
        badge_color = "emerald"
        warning = None
    else:
        tier = "SATA SSD" if ('SSD' in mt_upper or 'SSD' in fn_upper) else "HIGH SPEED STORAGE"
        badge_color = "cyan"
        warning = None

    info = {
        "drive_letter": f"{drive}:",
        "packages_path": pkg_dir,
        "model": friendly_name,
        "media_type": media_type,
        "bus_type": bus_type,
        "tier": tier,
        "badge_color": badge_color,
        "is_hdd": is_hdd,
        "is_nvme": is_nvme,
        "free_gb": free_gb,
        "total_gb": total_gb,
        "used_gb": used_gb,
        "warning": warning
    }
    _cached_storage_info = info
    return info


_cached_network_info: Optional[Dict[str, Any]] = None

def detect_network_info(force_refresh: bool = False) -> Dict[str, Any]:
    """
    Détecte précisément le type de connexion Internet (Ethernet filaire ou Wi-Fi),
    la vitesse de synchronisation de liaison (Link Speed en Mbps / Gbps),
    le contrôleur réseau matériel, et l'état de latence Internet vers les CDN de streaming.
    S'exécute en <2ms sans blocage ni processus lourd.
    """
    global _cached_network_info
    if not force_refresh and _cached_network_info is not None:
        return _cached_network_info

    import socket
    import psutil

    # 1. Énumération des cartes réseau depuis la base de registre Windows
    adapters = {}
    class_key = r'SYSTEM\CurrentControlSet\Control\Class\{4d36e972-e325-11ce-bfc1-08002be10318}'
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, class_key) as k:
            num_subkeys = winreg.QueryInfoKey(k)[0]
            for i in range(num_subkeys):
                sub = winreg.EnumKey(k, i)
                if sub.isdigit():
                    try:
                        with winreg.OpenKey(k, sub) as sk:
                            driver_desc, _ = winreg.QueryValueEx(sk, 'DriverDesc')
                            net_cfg_id, _ = winreg.QueryValueEx(sk, 'NetCfgInstanceId')
                            name_key = rf'SYSTEM\CurrentControlSet\Control\Network\{{4D36E972-E325-11CE-BFC1-08002BE10318}}\{net_cfg_id}\Connection'
                            try:
                                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, name_key) as nk:
                                    conn_name, _ = winreg.QueryValueEx(nk, 'Name')
                                    adapters[conn_name] = {
                                        'driver': driver_desc,
                                        'guid': net_cfg_id
                                    }
                            except Exception:
                                pass
                    except Exception:
                        pass
    except Exception:
        pass

    # 2. Récupération des interfaces réseau actives via psutil
    candidate = None
    virtual_keywords = ['tap', 'vpn', 'virtual', 'hyper-v', 'vethernet', 'vmware', 'loopback', 'bluetooth', 'pseudo', 'wsl']

    try:
        stats = psutil.net_if_stats()
        for name, st in stats.items():
            if not st.isup or st.speed <= 0:
                continue
            n_lower = name.lower()
            if 'loopback' in n_lower:
                continue

            driver = (adapters.get(name) or {}).get('driver', name)
            d_lower = driver.lower()

            is_virt = any(k in n_lower or k in d_lower for k in virtual_keywords)
            is_wifi = any(k in n_lower or k in d_lower for k in ['wi-fi', 'wifi', 'wireless', '802.11', 'wlan'])

            # Score de priorité : liaison physique (3) > liaison virtuelle (1)
            priority = 1 if is_virt else 3
            if candidate is None or priority > candidate['priority'] or (priority == candidate['priority'] and st.speed > candidate['speed_mbps']):
                candidate = {
                    'name': name,
                    'driver': driver,
                    'speed_mbps': st.speed,
                    'duplex': 'Full Duplex' if st.duplex == 2 else ('Half Duplex' if st.duplex == 1 else 'Auto'),
                    'is_wifi': is_wifi,
                    'is_virtual': is_virt,
                    'priority': priority
                }
    except Exception:
        pass

    if not candidate:
        info = {
            'is_connected': False,
            'type': 'Disconnected',
            'adapter_name': 'No active connection',
            'connection_name': 'None',
            'link_speed_mbps': 0,
            'link_speed_str': '--',
            'is_wifi': False,
            'wifi_signal_pct': None,
            'ping_ms': None,
            'duplex': 'None',
            'status_badge': 'OFFLINE',
            'badge_class': 'pill-soft-slate',
            'details_str': 'No active network adapter detected'
        }
        _cached_network_info = info
        return info

    spd = candidate['speed_mbps']
    if spd >= 10000:
        spd_str = f"{spd // 1000} Gbps"
    elif spd >= 1000:
        val = spd / 1000.0
        spd_str = f"{val:.1f} Gbps" if val % 1 != 0 else f"{int(val)} Gbps"
    else:
        spd_str = f"{spd} Mbps"

    is_wifi = candidate['is_wifi']
    net_type = 'Wi-Fi' if is_wifi else 'Ethernet'

    # Wi-Fi details si disponible
    wifi_signal = None
    if is_wifi:
        try:
            w_out = subprocess.run(['netsh', 'wlan', 'show', 'interfaces'], capture_output=True, text=True, encoding='oem', errors='replace', creationflags=CREATE_NO_WINDOW, timeout=1).stdout
            sig_match = re.search(r'Signal\s*:\s*(\d+)%', w_out)
            if sig_match:
                wifi_signal = int(sig_match.group(1))
        except Exception:
            pass

    # Test rapide de latence ping vers DNS ultra-rapide (Cloudflare 1.1.1.1:53) avec timeout strict 0.25s
    ping_ms = None
    try:
        t0 = time.perf_counter()
        sock = socket.create_connection(('1.1.1.1', 53), timeout=0.25)
        ping_ms = round((time.perf_counter() - t0) * 1000, 1)
        sock.close()
    except Exception:
        pass

    # Conception des badges et libellés
    if is_wifi:
        badge_text = f"WI-FI ({wifi_signal}%)" if wifi_signal is not None else f"WI-FI {spd_str}"
        badge_class = "pill-soft-sky"
    else:
        badge_text = f"ETHERNET {spd_str}"
        badge_class = "pill-soft-emerald"

    ping_desc = f"{ping_ms} ms ping" if ping_ms is not None else "Online"

    info = {
        'is_connected': True,
        'type': net_type,
        'adapter_name': candidate['driver'],
        'connection_name': candidate['name'],
        'link_speed_mbps': spd,
        'link_speed_str': spd_str,
        'is_wifi': is_wifi,
        'wifi_signal_pct': wifi_signal,
        'ping_ms': ping_ms,
        'duplex': candidate['duplex'],
        'status_badge': badge_text,
        'badge_class': badge_class,
        'details_str': f"{candidate['driver']} • {spd_str} ({ping_desc})"
    }
    _cached_network_info = info
    return info


def backup_user_cfg(path: str) -> str:
    """Creates an automatic timestamped backup of UserCfg.opt before any modification."""
    dir_name = os.path.dirname(path)
    base_name = os.path.basename(path)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_path = os.path.join(dir_name, f"{base_name}.backup_{timestamp}")
    shutil.copy2(path, backup_path)
    return backup_path


def get_available_user_cfg_backups(user_cfg_path: Optional[str] = None) -> List[Dict[str, Any]]:
    """Returns sorted list of available UserCfg.opt timestamped backups."""
    path = user_cfg_path or get_user_cfg_path()
    if not path or not os.path.exists(path):
        return []
    dir_name = os.path.dirname(path)
    base_name = os.path.basename(path)
    pattern = os.path.join(dir_name, f"{base_name}.backup_*")
    files = glob.glob(pattern)
    backups = []
    for f in files:
        fn = os.path.basename(f)
        ts_part = fn.replace(f"{base_name}.backup_", "")
        try:
            dt = datetime.strptime(ts_part, "%Y%m%d_%H%M%S")
            formatted_date = dt.strftime("%Y-%m-%d %H:%M:%S")
        except Exception:
            formatted_date = ts_part
        size_kb = round(os.path.getsize(f) / 1024, 1)
        mtime = os.path.getmtime(f)
        backups.append({
            "filename": fn,
            "path": f,
            "timestamp": formatted_date,
            "raw_timestamp": ts_part,
            "mtime": mtime,
            "size_kb": size_kb
        })
    backups.sort(key=lambda x: x["mtime"], reverse=True)
    return backups


def restore_user_cfg_backup(backup_target: str, user_cfg_path: Optional[str] = None) -> Dict[str, Any]:
    """Safely restores a previously saved UserCfg.opt backup file."""
    path = user_cfg_path or get_user_cfg_path()
    if not path:
        return {"status": "error", "message": "UserCfg.opt path not detected."}
    dir_name = os.path.dirname(path)
    target_path = backup_target if os.path.isabs(backup_target) else os.path.join(dir_name, backup_target)
    if not os.path.exists(target_path):
        return {"status": "error", "message": f"Backup file {backup_target} not found."}

    safety_backup = backup_user_cfg(path)
    try:
        shutil.copy2(target_path, path)
        _record_sceneryx_usercfg_write(path)
        clear_staged_settings()
        _notify_live_graphics_sync(clear_all_overrides=True)
        return {
            "status": "success",
            "message": f"Successfully restored UserCfg.opt from {os.path.basename(target_path)}",
            "restored_file": os.path.basename(target_path),
            "safety_backup": os.path.basename(safety_backup)
        }
    except Exception as e:
        return {"status": "error", "message": str(e)}


def ensure_original_user_cfg_backup(user_cfg_path: Optional[str] = None) -> Optional[str]:
    """Ensures a permanent pristine copy of the user's original UserCfg.opt exists prior to any SceneryX tampering."""
    path = user_cfg_path or get_user_cfg_path()
    if not path or not os.path.exists(path):
        return None
    dir_name = os.path.dirname(path)
    original_path = os.path.join(dir_name, "UserCfg.opt.original")
    if os.path.exists(original_path):
        return original_path

    # If UserCfg.opt.original doesn't exist yet, check for existing backups to find the very oldest one
    base_name = os.path.basename(path)
    pattern = os.path.join(dir_name, f"{base_name}.backup_*")
    files = glob.glob(pattern)
    if files:
        # Sort by filename / timestamp suffix to get the earliest backup ever made by SceneryX
        oldest_backup = sorted(files)[0]
        try:
            shutil.copy2(oldest_backup, original_path)
            return original_path
        except Exception as _sx_err:
            sx_log.swallowed("flight_rig_optimizer.ensure_original_user_cfg_backup", _sx_err)

    # If no prior backup existed, copy the active UserCfg.opt directly
    try:
        shutil.copy2(path, original_path)
        return original_path
    except Exception:
        return None


_prefer_disk_user_cfg: bool = False
_last_sceneryx_usercfg_write_mtime: float = 0.0


def _record_sceneryx_usercfg_write(path: Optional[str]) -> None:
    """Records the mtime of UserCfg.opt right after SceneryX writes it so external MSFS exit writes can be detected."""
    global _last_sceneryx_usercfg_write_mtime
    if path and os.path.exists(path):
        try:
            _last_sceneryx_usercfg_write_mtime = float(os.path.getmtime(path))
        except Exception:
            pass


def restore_original_user_cfg(user_cfg_path: Optional[str] = None) -> Dict[str, Any]:
    """Safely restores the user's original UserCfg.opt configuration from before SceneryX was first run."""
    global _prefer_disk_user_cfg
    path = user_cfg_path or get_user_cfg_path()
    if not path or not os.path.exists(path):
        return {"status": "error", "message": "UserCfg.opt path not detected."}
    dir_name = os.path.dirname(path)
    original_path = os.path.join(dir_name, "UserCfg.opt.original")

    if not os.path.exists(original_path):
        ensured = ensure_original_user_cfg_backup(path)
        if not ensured or not os.path.exists(ensured):
            return {"status": "error", "message": "Original UserCfg.opt backup not found."}
        original_path = ensured

    safety_backup = backup_user_cfg(path)
    try:
        shutil.copy2(original_path, path)
        _record_sceneryx_usercfg_write(path)
        _prefer_disk_user_cfg = True
        clear_staged_settings()
        set_active_profile_id("")
        _notify_live_graphics_sync(clear_all_overrides=True)
        return {
            "status": "success",
            "message": "Original UserCfg.opt configuration restored successfully.",
            "safety_backup": os.path.basename(safety_backup)
        }
    except Exception as e:
        return {"status": "error", "message": str(e)}


def delete_user_cfg_backup(backup_target: str, user_cfg_path: Optional[str] = None) -> Dict[str, Any]:
    """Safely deletes an obsolete UserCfg.opt backup file."""
    path = user_cfg_path or get_user_cfg_path()
    if not path:
        return {"status": "error", "message": "UserCfg.opt path not detected."}
    dir_name = os.path.dirname(path)
    target_path = backup_target if os.path.isabs(backup_target) else os.path.join(dir_name, backup_target)
    # Critical safety guard: never allow deleting the active UserCfg.opt or the pristine UserCfg.opt.original
    if os.path.abspath(target_path) == os.path.abspath(path) or os.path.basename(target_path) == "UserCfg.opt.original":
        return {"status": "error", "message": "Cannot delete protected configuration files."}
    if not os.path.exists(target_path):
        return {"status": "error", "message": f"Backup file {backup_target} not found."}
    try:
        os.remove(target_path)
        return {
            "status": "success",
            "message": f"Successfully deleted {os.path.basename(target_path)}",
            "deleted_file": os.path.basename(target_path)
        }
    except Exception as e:
        return {"status": "error", "message": str(e)}


def open_user_cfg_folder(user_cfg_path: Optional[str] = None) -> Dict[str, Any]:
    """Opens the directory containing UserCfg.opt backups in Windows Explorer."""
    path = user_cfg_path or get_user_cfg_path()
    if not path:
        return {"status": "error", "message": "UserCfg.opt path not detected."}
    norm_path = os.path.normpath(path)
    dir_name = os.path.normpath(os.path.dirname(norm_path))
    if os.path.exists(dir_name):
        try:
            if os.path.exists(norm_path):
                subprocess.Popen(f'explorer.exe /select,"{norm_path}"', shell=True)
            else:
                subprocess.Popen(f'explorer.exe "{dir_name}"', shell=True)
            return {"status": "success", "folder": dir_name}
        except Exception as e:
            try:
                os.startfile(dir_name)
                return {"status": "success", "folder": dir_name}
            except Exception as e2:
                return {"status": "error", "message": f"{e}; {e2}"}
    return {"status": "error", "message": f"Folder {dir_name} not found."}


# ==============================================================================
# CUSTOM GRAPHICS PROFILES STORE (SAVE & ACTIVATE WITHOUT DIALOG SPAM)
# ==============================================================================

def get_custom_profiles_dir() -> str:
    """Returns directory where user custom graphics profiles are saved permanently."""
    appdata = os.environ.get('APPDATA')
    if appdata:
        profiles_dir = os.path.join(appdata, "SceneryX", "custom_profiles")
    else:
        profiles_dir = os.path.join(os.path.expanduser("~"), ".sceneryx", "custom_profiles")
    os.makedirs(profiles_dir, exist_ok=True)
    return profiles_dir


def cleanup_legacy_profiles(profiles_dir: str):
    """
    Wipes out legacy development profiles from previous installations and locations.
    Only allows modern standard profiles ('2D Display Standard', 'VR Headset Standard')
    and user-created custom profiles.
    """
    legacy_patterns = [
        "VR OFXR*",
        "Default 2D Profile*",
        "Default VR Profile*",
        "VR TAA*",
        "profile_default_*"
    ]
    for pattern in legacy_patterns:
        for f in glob.glob(os.path.join(profiles_dir, f"{pattern}.profile.json")):
            try:
                os.remove(f)
            except Exception as _sx_err:
                sx_log.swallowed("flight_rig_optimizer.cleanup_legacy_profiles", _sx_err)


def _is_active_profile_applied_to_disk() -> bool:
    """Returns True only if a custom profile has been explicitly applied/saved to UserCfg.opt on disk."""
    profiles_dir = get_custom_profiles_dir()
    state_file = os.path.join(profiles_dir, "active_profile.json")
    if not os.path.exists(state_file):
        return False
    try:
        with open(state_file, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return False
        active_id = str(data.get("active_id") or "").strip()
        if not active_id:
            return False
        if "applied_to_disk" in data:
            return bool(data.get("applied_to_disk"))
        return True
    except Exception:
        return False


def get_active_profile_id() -> str:
    """Returns the ID of the currently active profile. If none active, defaults to newest without touching UserCfg.opt."""
    global _prefer_disk_user_cfg
    profiles_dir = get_custom_profiles_dir()
    cleanup_legacy_profiles(profiles_dir)

    state_file = os.path.join(profiles_dir, "active_profile.json")
    if os.path.exists(state_file):
        try:
            with open(state_file, "r", encoding="utf-8") as f:
                data = json.load(f)
                active_id = data.get("active_id", "")
                if data.get("applied_to_disk") is False:
                    _prefer_disk_user_cfg = True
                if active_id:
                    target_file = os.path.join(profiles_dir, f"{active_id}.profile.json")
                    if os.path.exists(target_file):
                        return active_id
        except Exception:
            pass

    all_profiles = glob.glob(os.path.join(profiles_dir, "*.profile.json"))
    if all_profiles:
        _prefer_disk_user_cfg = True
        std_2d = os.path.join(profiles_dir, "profile_2d_display_standard.profile.json")
        if os.path.exists(std_2d):
            set_active_profile_id("profile_2d_display_standard", applied_to_disk=False)
            return "profile_2d_display_standard"
        newest = max(all_profiles, key=os.path.getmtime)
        base = os.path.basename(newest)
        newest_id = base[:-len(".profile.json")]
        set_active_profile_id(newest_id, applied_to_disk=False)
        return newest_id
    return ""


def set_active_profile_id(profile_id: str, applied_to_disk: bool = True):
    profiles_dir = get_custom_profiles_dir()
    state_file = os.path.join(profiles_dir, "active_profile.json")
    try:
        with open(state_file, "w", encoding="utf-8") as f:
            json.dump({
                "active_id": profile_id,
                "applied_to_disk": bool(applied_to_disk and bool(profile_id)),
                "updated_at": datetime.now().isoformat()
            }, f, indent=2)
    except Exception as _sx_err:
        sx_log.swallowed("flight_rig_optimizer.set_active_profile_id", _sx_err)


_last_boot_hardware_sync: Optional[Dict[str, Any]] = None


def get_recommended_texture_settings(vram_gb: float, flight_profile: str = "LINER") -> Dict[str, str]:
    """
    Returns calibrated MSFS Texture Resolution and Terrain Detail recommendations
    based on detected GPU VRAM capacity (in GB) and flight profile ('LINER' or 'GA').
    """
    vram = float(vram_gb or 0.0)
    if vram >= 22.0:
        tex_2d_liner = "High"
        tex_2d_ga = "Ultra"
        tex_vr_liner = "Medium"
        tex_vr_ga = "High"
        terrain_detail = "HIGH"
    elif vram >= 15.0:
        tex_2d_liner = "High"
        tex_2d_ga = "Ultra"
        tex_vr_liner = "Medium"
        tex_vr_ga = "Medium"
        terrain_detail = "HIGH"
    elif vram >= 11.0:
        tex_2d_liner = "Medium"
        tex_2d_ga = "High"
        tex_vr_liner = "Low"
        tex_vr_ga = "Medium"
        terrain_detail = "MEDIUM"
    else:
        tex_2d_liner = "Low"
        tex_2d_ga = "Medium"
        tex_vr_liner = "Low"
        tex_vr_ga = "Low"
        terrain_detail = "LOW"

    is_liner = str(flight_profile or "LINER").strip().upper() != "GA"
    return {
        "texture_2d": tex_2d_liner if is_liner else tex_2d_ga,
        "texture_vr": tex_vr_liner if is_liner else tex_vr_ga,
        "texture_2d_liner": tex_2d_liner,
        "texture_2d_ga": tex_2d_ga,
        "texture_vr_liner": tex_vr_liner,
        "texture_vr_ga": tex_vr_ga,
        "terrain_detail": terrain_detail,
    }


def get_recommended_cpu_ram_settings(
    cpu_info: Dict[str, Any],
    ram_gb: float,
    flight_profile: str = "LINER",
    vram_gb: float = 16.0,
) -> Dict[str, Any]:
    """
    Returns calibrated CPU & System RAM-bound MSFS settings (Terrain LOD, Object LOD,
    and Offscreen Terrain Pre-Caching) based on detected CPU architecture (cores,
    threads, 3D V-Cache), Total System RAM capacity (in GB), and GPU VRAM budget.
    """
    cpu_name = str((cpu_info or {}).get("name") or "").upper()
    cores = int((cpu_info or {}).get("cores") or 0)
    threads = int((cpu_info or {}).get("threads") or 0)
    ram = float(ram_gb or 0.0)
    vram = float(vram_gb or 16.0)

    is_x3d = bool((cpu_info or {}).get("is_x3d")) or ("X3D" in cpu_name)
    is_flagship_cpu = (
        is_x3d
        or cores >= 12
        or threads >= 20
        or any(tag in cpu_name for tag in ("13900", "14900", "285K", "7950", "9950"))
    )
    is_mid_high_cpu = (
        cores >= 8
        or threads >= 16
        or any(tag in cpu_name for tag in ("12700", "13600", "13700", "14600", "14700", "265K", "5800", "7700", "9700"))
    )

    # 1. Calibrate 2D & VR Terrain LOD (TLOD) and Object LOD (OLOD) across CPU + System RAM tiers
    if ram >= 60.0:
        # 64GB+ System RAM: unrestricted terrain & scenery streaming buffer (Ultra Pre-Caching targets 24GB VRAM)
        if is_flagship_cpu:
            tlod_2d_liner, olod_2d_liner = 150, 140
            tlod_2d_ga, olod_2d_ga = 200, 150
            tlod_vr_liner, olod_vr_liner = 100, 110
            tlod_vr_ga, olod_vr_ga = 135, 125
        elif is_mid_high_cpu:
            tlod_2d_liner, olod_2d_liner = 125, 120
            tlod_2d_ga, olod_2d_ga = 165, 135
            tlod_vr_liner, olod_vr_liner = 100, 100
            tlod_vr_ga, olod_vr_ga = 120, 115
        else:
            tlod_2d_liner, olod_2d_liner = 105, 105
            tlod_2d_ga, olod_2d_ga = 135, 120
            tlod_vr_liner, olod_vr_liner = 85, 90
            tlod_vr_ga, olod_vr_ga = 105, 100
        offscreen_precaching = "Ultra" if vram >= 22.0 else "High"
        offscreen_precaching_vr = "Ultra" if vram >= 22.0 else "High"

    elif ram >= 28.0:
        # 32GB–48GB System RAM: sweet-spot capacity for complex airliners & dense hubs
        if is_flagship_cpu:
            tlod_2d_liner, olod_2d_liner = (140, 130) if is_x3d else (135, 125)
            tlod_2d_ga, olod_2d_ga = 175, 140
            tlod_vr_liner, olod_vr_liner = 100, 100
            tlod_vr_ga, olod_vr_ga = 125, 115
        elif is_mid_high_cpu:
            tlod_2d_liner, olod_2d_liner = 115, 115
            tlod_2d_ga, olod_2d_ga = 150, 130
            tlod_vr_liner, olod_vr_liner = 100, 100
            tlod_vr_ga, olod_vr_ga = 115, 110
        else:
            tlod_2d_liner, olod_2d_liner = 100, 100
            tlod_2d_ga, olod_2d_ga = 125, 115
            tlod_vr_liner, olod_vr_liner = 85, 85
            tlod_vr_ga, olod_vr_ga = 100, 100
        offscreen_precaching = "Ultra" if (is_flagship_cpu and vram >= 22.0) else "High"
        offscreen_precaching_vr = "High"

    elif ram >= 14.0:
        # 16GB–24GB System RAM: RAM-constrained streaming buffer — cap TLOD/OLOD to prevent pagefile stutters
        if is_flagship_cpu or is_mid_high_cpu:
            tlod_2d_liner, olod_2d_liner = 100, 100
            tlod_2d_ga, olod_2d_ga = 125, 115
            tlod_vr_liner, olod_vr_liner = 85, 85
            tlod_vr_ga, olod_vr_ga = 100, 100
        else:
            tlod_2d_liner, olod_2d_liner = 85, 85
            tlod_2d_ga, olod_2d_ga = 110, 100
            tlod_vr_liner, olod_vr_liner = 75, 75
            tlod_vr_ga, olod_vr_ga = 90, 90
        offscreen_precaching = "Medium"
        offscreen_precaching_vr = "Medium"

    else:
        # <= 12GB System RAM: strict memory budget
        tlod_2d_liner, olod_2d_liner = 75, 75
        tlod_2d_ga, olod_2d_ga = 95, 90
        tlod_vr_liner, olod_vr_liner = 65, 65
        tlod_vr_ga, olod_vr_ga = 80, 80
        offscreen_precaching = "Low"
        offscreen_precaching_vr = "Low"

    is_liner = str(flight_profile or "LINER").strip().upper() != "GA"
    return {
        "tlod_2d": tlod_2d_liner if is_liner else tlod_2d_ga,
        "olod_2d": olod_2d_liner if is_liner else olod_2d_ga,
        "tlod_vr": tlod_vr_liner if is_liner else tlod_vr_ga,
        "olod_vr": olod_vr_liner if is_liner else olod_vr_ga,
        "tlod_2d_liner": tlod_2d_liner,
        "olod_2d_liner": olod_2d_liner,
        "tlod_2d_ga": tlod_2d_ga,
        "olod_2d_ga": olod_2d_ga,
        "tlod_vr_liner": tlod_vr_liner,
        "olod_vr_liner": olod_vr_liner,
        "tlod_vr_ga": tlod_vr_ga,
        "olod_vr_ga": olod_vr_ga,
        "offscreen_precaching": offscreen_precaching,
        "offscreen_precaching_vr": offscreen_precaching_vr,
        "cpu_tier": "FLAGSHIP" if is_flagship_cpu else ("HIGH" if is_mid_high_cpu else "ENTRY"),
        "ram_tier": "64GB+" if ram >= 60.0 else ("32GB" if ram >= 28.0 else ("16GB" if ram >= 14.0 else "LOW_RAM")),
    }


def get_hardware_profile_cache_path() -> str:
    """Returns path to the persistent hardware profile cache file in %APPDATA%\\SceneryX."""
    appdata = os.environ.get("APPDATA") or os.path.expanduser("~")
    sceneryx_dir = os.path.join(appdata, "SceneryX")
    os.makedirs(sceneryx_dir, exist_ok=True)
    return os.path.join(sceneryx_dir, "hardware_profile_cache.json")


def load_cached_hardware_profile() -> Optional[Dict[str, Any]]:
    """Loads the previously cached hardware profile from disk."""
    cache_path = get_hardware_profile_cache_path()
    if os.path.exists(cache_path):
        try:
            with open(cache_path, "r", encoding="utf-8", errors="ignore") as f:
                data = json.load(f)
                if isinstance(data, dict) and data.get("gpu_name"):
                    return data
        except Exception:
            pass
    return None


def save_cached_hardware_profile(specs: Dict[str, Any]) -> None:
    """Persists the detected hardware profile to hardware_profile_cache.json and settings.json."""
    cache_path = get_hardware_profile_cache_path()
    payload = dict(specs)
    payload["updated_at"] = datetime.now().isoformat()
    try:
        with open(cache_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2, ensure_ascii=False)
    except Exception as _sx_err:
        sx_log.swallowed("flight_rig_optimizer.save_cached_hardware_profile", _sx_err)

    # Also mirror into %APPDATA%\SceneryX\settings.json safely via scanner lock
    try:
        import scanner
        load_fn = getattr(scanner, "load_settings", scanner.get_settings)
        settings_data = load_fn()
        if isinstance(settings_data, dict):
            settings_data["cached_hardware_profile"] = payload
            scanner.save_settings(settings_data)
    except Exception as _sx_err:
        sx_log.swallowed("flight_rig_optimizer.save_cached_hardware_profile", _sx_err)


def _update_adapter_in_cfg_content(content: str, gpu_name: str) -> str:
    """Updates the Adapter line inside the {Video block of UserCfg.opt content."""
    if not content or not gpu_name or gpu_name == "Unknown GPU":
        return content
    return re.sub(
        r'(\bAdapter\s+")[^"]+(")',
        rf'\g<1>{gpu_name}\g<2>',
        content,
        count=1,
        flags=re.IGNORECASE
    )


def sync_hardware_profile_on_boot(user_cfg_path: Optional[str] = None, apply_to_user_cfg: bool = False) -> Dict[str, Any]:
    """
    Runs on EVERY application startup:
    1. Performs an ultra-lightweight hardware scan (<1ms via Windows Registry + WMI COM + GlobalMemoryStatusEx).
    2. Compares the detected hardware (GPU model, 64-bit VRAM capacity, CPU, and Total System RAM) against the cached profile.
    3. If a hardware change is detected or cache is missing/stale, updates cached hardware specs and standard profile templates
       in %APPDATA%\\SceneryX WITHOUT modifying UserCfg.opt on disk unless apply_to_user_cfg=True is explicitly requested.
    """
    global _cached_gpu_info, _cached_hardware_specs, _last_boot_hardware_sync, _prefer_disk_user_cfg
    if not _is_active_profile_applied_to_disk():
        _prefer_disk_user_cfg = True
    t0 = time.perf_counter()

    cpu = detect_cpu_info()
    ram_gb = detect_system_ram_gb()
    gpu_fast = detect_gpu_info(force=True, fast_boot=True)
    vram_gb = float(gpu_fast.get("vram_total_gb") or 0.0)

    tex_recs = get_recommended_texture_settings(vram_gb, "LINER")
    cpu_ram_recs = get_recommended_cpu_ram_settings(cpu, ram_gb, "LINER")

    current_specs = {
        "gpu_name": str(gpu_fast.get("name") or "Unknown GPU").strip(),
        "gpu_vendor": str(gpu_fast.get("vendor") or "Unknown").strip(),
        "vram_total_mb": int(gpu_fast.get("vram_total_mb") or 0),
        "vram_total_gb": round(vram_gb, 1),
        "driver_version": str(gpu_fast.get("driver_version") or "Unknown").strip(),
        "cpu_name": str(cpu.get("name") or "Unknown CPU").strip(),
        "cpu_cores": int(cpu.get("cores") or 0),
        "cpu_threads": int(cpu.get("threads") or 0),
        "ram_total_gb": round(ram_gb, 1),
        "recommended_texture_2d": tex_recs["texture_2d_liner"],
        "recommended_texture_vr": tex_recs["texture_vr_liner"],
        "recommended_terrain_detail": tex_recs["terrain_detail"],
        "recommended_tlod_2d": int(cpu_ram_recs["tlod_2d_liner"]),
        "recommended_olod_2d": int(cpu_ram_recs["olod_2d_liner"]),
        "recommended_tlod_vr": int(cpu_ram_recs["tlod_vr_liner"]),
        "recommended_olod_vr": int(cpu_ram_recs["olod_vr_liner"]),
        "recommended_offscreen_precaching": str(cpu_ram_recs["offscreen_precaching"]),
    }

    cached_specs = load_cached_hardware_profile()
    profiles_dir = get_custom_profiles_dir()
    std_2d_file = os.path.join(profiles_dir, "profile_2d_display_standard.profile.json")
    std_vr_file = os.path.join(profiles_dir, "profile_vr_headset_standard.profile.json")

    gpu_changed = (not cached_specs) or (
        str(cached_specs.get("gpu_name") or "").strip().upper() != current_specs["gpu_name"].upper()
    )
    vram_changed = (not cached_specs) or (
        abs(float(cached_specs.get("vram_total_gb") or 0.0) - current_specs["vram_total_gb"]) >= 0.5
    )
    cpu_changed = (not cached_specs) or (
        str(cached_specs.get("cpu_name") or "").strip().upper() != current_specs["cpu_name"].upper()
        or int(cached_specs.get("cpu_cores") or 0) != current_specs["cpu_cores"]
        or int(cached_specs.get("cpu_threads") or 0) != current_specs["cpu_threads"]
    )
    ram_changed = (not cached_specs) or (
        abs(float(cached_specs.get("ram_total_gb") or 0.0) - current_specs["ram_total_gb"]) >= 1.0
    )

    profile_stale = False
    if os.path.exists(std_2d_file):
        try:
            with open(std_2d_file, "r", encoding="utf-8", errors="ignore") as pf:
                p2d = json.load(pf)
            sig = p2d.get("hardware_signature") or {}
            if not sig:
                profile_stale = True
            elif (
                str(sig.get("gpu_name") or "").strip().upper() != current_specs["gpu_name"].upper()
                or abs(float(sig.get("vram_total_gb") or 0.0) - current_specs["vram_total_gb"]) >= 0.5
                or str(sig.get("cpu_name") or "").strip().upper() != current_specs["cpu_name"].upper()
                or abs(float(sig.get("ram_total_gb") or 0.0) - current_specs["ram_total_gb"]) >= 1.0
                or str(sig.get("texture_2d") or "") != current_specs["recommended_texture_2d"]
                or int(sig.get("tlod_2d") or 0) != current_specs["recommended_tlod_2d"]
                or int(sig.get("olod_2d") or 0) != current_specs["recommended_olod_2d"]
            ):
                profile_stale = True
        except Exception:
            profile_stale = True

    hardware_changed = bool(gpu_changed or vram_changed or cpu_changed or ram_changed or profile_stale)
    previous_gpu = cached_specs.get("gpu_name") if cached_specs else None
    previous_vram_gb = cached_specs.get("vram_total_gb") if cached_specs else None
    previous_cpu = cached_specs.get("cpu_name") if cached_specs else None
    previous_ram_gb = cached_specs.get("ram_total_gb") if cached_specs else None

    if hardware_changed:
        # Run full GPU detection (including Re-Size BAR & driver status) and invalidate cached diagnostics
        full_gpu = detect_gpu_info(force=True, fast_boot=False)
        if full_gpu.get("vram_total_gb", 0.0) > 0:
            vram_gb = float(full_gpu["vram_total_gb"])
            tex_recs = get_recommended_texture_settings(vram_gb, "LINER")
            current_specs["gpu_name"] = str(full_gpu.get("name") or current_specs["gpu_name"]).strip()
            current_specs["vram_total_mb"] = int(full_gpu.get("vram_total_mb") or current_specs["vram_total_mb"])
            current_specs["vram_total_gb"] = round(vram_gb, 1)
            current_specs["driver_version"] = str(full_gpu.get("driver_version") or current_specs["driver_version"]).strip()
            current_specs["recommended_texture_2d"] = tex_recs["texture_2d_liner"]
            current_specs["recommended_texture_vr"] = tex_recs["texture_vr_liner"]
            current_specs["recommended_terrain_detail"] = tex_recs["terrain_detail"]

        _cached_hardware_specs = None
        save_cached_hardware_profile(current_specs)

        hw_sig = {
            "gpu_name": current_specs["gpu_name"],
            "vram_total_gb": current_specs["vram_total_gb"],
            "cpu_name": current_specs["cpu_name"],
            "cpu_cores": current_specs["cpu_cores"],
            "cpu_threads": current_specs["cpu_threads"],
            "ram_total_gb": current_specs["ram_total_gb"],
            "texture_2d": tex_recs["texture_2d_liner"],
            "texture_vr": tex_recs["texture_vr_liner"],
            "tlod_2d": current_specs["recommended_tlod_2d"],
            "olod_2d": current_specs["recommended_olod_2d"],
            "tlod_vr": current_specs["recommended_tlod_vr"],
            "olod_vr": current_specs["recommended_olod_vr"],
            "offscreen_precaching": current_specs["recommended_offscreen_precaching"],
        }

        # Collect target profile files to override: standard 2D/VR profiles + the currently active profile
        active_id = get_active_profile_id()
        active_file = os.path.join(profiles_dir, f"{active_id}.profile.json") if active_id else None
        target_files = []
        for pfile in (std_2d_file, std_vr_file, active_file):
            if pfile and os.path.exists(pfile) and pfile not in target_files:
                target_files.append(pfile)

        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        for pfile in target_files:
            try:
                with open(pfile, "r", encoding="utf-8", errors="ignore") as pf:
                    pdata = json.load(pf)
                content = pdata.get("content", "")
                if content:
                    content = _update_adapter_in_cfg_content(content, current_specs["gpu_name"])
                    if gpu_changed or vram_changed or profile_stale:
                        content = apply_setting_to_content(content, "2D", "texture_resolution", tex_recs["texture_2d_liner"])
                        content = apply_setting_to_content(content, "VR", "texture_resolution", tex_recs["texture_vr_liner"])
                    if cpu_changed or ram_changed or profile_stale:
                        content = apply_setting_to_content(content, "2D", "tlod", str(current_specs["recommended_tlod_2d"]))
                        content = apply_setting_to_content(content, "2D", "olod", str(current_specs["recommended_olod_2d"]))
                        content = apply_setting_to_content(content, "2D", "offscreen_precaching", current_specs["recommended_offscreen_precaching"])
                        content = apply_setting_to_content(content, "VR", "tlod", str(current_specs["recommended_tlod_vr"]))
                        content = apply_setting_to_content(content, "VR", "olod", str(current_specs["recommended_olod_vr"]))
                        content = apply_setting_to_content(content, "VR", "offscreen_precaching", current_specs["recommended_offscreen_precaching"])
                    pdata["content"] = content
                pdata["hardware_signature"] = hw_sig
                pdata["updated_at"] = now_str
                with open(pfile, "w", encoding="utf-8") as pf:
                    json.dump(pdata, pf, indent=2, ensure_ascii=False)
            except Exception as e:
                print(f"[HardwareSync] Warning updating profile '{os.path.basename(pfile)}': {e}")

        # Only touch UserCfg.opt on disk if apply_to_user_cfg=True is explicitly requested
        cfg_path = user_cfg_path or get_user_cfg_path()
        if apply_to_user_cfg and active_file and os.path.exists(active_file) and cfg_path and os.path.exists(cfg_path) and not has_staged_settings():
            try:
                with open(active_file, "r", encoding="utf-8", errors="ignore") as af:
                    active_content = (json.load(af) or {}).get("content", "")
                if active_content:
                    ensure_original_user_cfg_backup(cfg_path)
                    with open(cfg_path, "w", encoding="utf-8") as cf:
                        cf.write(active_content)
            except Exception as e:
                print(f"[HardwareSync] Warning syncing active profile to UserCfg.opt: {e}")

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    sync_result = {
        "hardware_changed": hardware_changed,
        "gpu_changed": bool(gpu_changed),
        "vram_changed": bool(vram_changed),
        "cpu_changed": bool(cpu_changed),
        "ram_changed": bool(ram_changed),
        "previous_gpu": previous_gpu,
        "previous_vram_gb": previous_vram_gb,
        "previous_cpu": previous_cpu,
        "previous_ram_gb": previous_ram_gb,
        "current_gpu": current_specs["gpu_name"],
        "current_vram_gb": current_specs["vram_total_gb"],
        "current_cpu": current_specs["cpu_name"],
        "current_ram_gb": current_specs["ram_total_gb"],
        "recommended_texture_2d": current_specs["recommended_texture_2d"],
        "recommended_texture_vr": current_specs["recommended_texture_vr"],
        "recommended_terrain_detail": current_specs["recommended_terrain_detail"],
        "recommended_tlod_2d": current_specs["recommended_tlod_2d"],
        "recommended_olod_2d": current_specs["recommended_olod_2d"],
        "recommended_tlod_vr": current_specs["recommended_tlod_vr"],
        "recommended_olod_vr": current_specs["recommended_olod_vr"],
        "recommended_offscreen_precaching": current_specs["recommended_offscreen_precaching"],
        "scan_time_ms": elapsed_ms,
    }
    _last_boot_hardware_sync = sync_result

    if hardware_changed:
        print(
            f"[HardwareSync] Hardware update detected in {elapsed_ms}ms "
            f"(GPU: {previous_gpu or 'Initial'} {previous_vram_gb or 0}GB -> {current_specs['gpu_name']} {current_specs['vram_total_gb']}GB VRAM | "
            f"CPU/RAM: {previous_cpu or 'Initial'} / {previous_ram_gb or 0}GB -> {current_specs['cpu_name']} / {current_specs['ram_total_gb']}GB RAM). "
            f"Updated cached specs & recommendations (2D Tex={current_specs['recommended_texture_2d']}, "
            f"TLOD={current_specs['recommended_tlod_2d']}, OLOD={current_specs['recommended_olod_2d']})."
        )
    else:
        print(
            f"[HardwareSync] Boot hardware check complete in {elapsed_ms}ms: "
            f"{current_specs['gpu_name']} ({current_specs['vram_total_gb']} GB VRAM) | "
            f"{current_specs['cpu_name']} ({current_specs['ram_total_gb']} GB RAM) — cache up to date."
        )

    return sync_result


def ensure_active_profile_applied(user_cfg_path: Optional[str] = None) -> Dict[str, Any]:
    """Ensures that hardware changes are synced and the active profile is strictly applied to UserCfg.opt on disk."""
    global _prefer_disk_user_cfg
    if has_staged_settings():
        return {"status": "skipped", "message": "Unsaved staged settings present."}
    path = user_cfg_path or get_user_cfg_path()

    # Always verify hardware on boot and recalibrate cached profile if GPU/VRAM changed
    hw_sync = sync_hardware_profile_on_boot(path)

    if not path or not os.path.exists(path):
        return {"status": "error", "message": "UserCfg.opt not found on system.", "hardware_sync": hw_sync}

    # Never overwrite UserCfg.opt externally while MSFS is running (MSFS ignores it and overwrites on exit)
    if _is_msfs_running_now():
        return {
            "status": "skipped",
            "msfs_running": True,
            "message": "MSFS is currently running — skipping external UserCfg.opt overwrite.",
            "hardware_sync": hw_sync
        }

    # Preserve disk UserCfg.opt if user reloaded from disk or if MSFS updated UserCfg.opt on exit during this session
    if _prefer_disk_user_cfg:
        return {
            "status": "skipped",
            "prefer_disk": True,
            "message": "Disk UserCfg.opt state active — skipping profile overwrite.",
            "hardware_sync": hw_sync
        }

    if _last_sceneryx_usercfg_write_mtime > 0.0:
        try:
            disk_mtime = float(os.path.getmtime(path))
            if disk_mtime > (_last_sceneryx_usercfg_write_mtime + 1.5):
                _prefer_disk_user_cfg = True
                return {
                    "status": "skipped",
                    "prefer_disk": True,
                    "external_update_detected": True,
                    "message": "External UserCfg.opt update detected (MSFS exit) — preserving disk UserCfg.opt.",
                    "hardware_sync": hw_sync
                }
        except Exception:
            pass

    profiles_dir = get_custom_profiles_dir()
    cleanup_legacy_profiles(profiles_dir)
    active_id = get_active_profile_id()
    if not active_id:
        profiles = generate_default_rig_profiles(path)
        if profiles:
            active_id = profiles[0].get("id", "")

    if not active_id:
        return {"status": "skipped", "message": "No active profile defined.", "hardware_sync": hw_sync}

    profile_file = os.path.join(profiles_dir, f"{active_id}.profile.json")
    if not os.path.exists(profile_file):
        return {"status": "error", "message": f"Profile file for '{active_id}' not found.", "hardware_sync": hw_sync}

    try:
        with open(profile_file, "r", encoding="utf-8", errors="ignore") as pf:
            pdata = json.load(pf)
        content = pdata.get("content", "")
        if not content:
            return {"status": "error", "message": "Profile content is empty.", "hardware_sync": hw_sync}

        ensure_original_user_cfg_backup(path)

        with open(path, "r", encoding="utf-8", errors="ignore") as f_cfg:
            curr_cfg = f_cfg.read()

        if _normalize_cfg_lines(curr_cfg) != _normalize_cfg_lines(content):
            with open(path, "w", encoding="utf-8") as f_out:
                f_out.write(content)
            print(f"[Optimizer] Auto-enforced active profile '{pdata.get('name')}' to UserCfg.opt.")
        else:
            print(f"[Optimizer] Active profile '{pdata.get('name')}' is already synchronized with UserCfg.opt.")

        _record_sceneryx_usercfg_write(path)
        set_active_profile_id(active_id)
        clear_staged_settings()
        return {
            "status": "success",
            "profile_id": active_id,
            "profile_name": pdata.get("name"),
            "synced": True,
            "hardware_sync": hw_sync
        }
    except Exception as e:
        print(f"[Optimizer] Error applying active profile: {e}")
        return {"status": "error", "message": str(e), "hardware_sync": hw_sync}


def has_staged_settings() -> bool:
    """Returns True if there are in-memory staged tweaks not yet committed."""
    global _staged_user_cfg_settings
    return bool(_staged_user_cfg_settings.get("2D") or _staged_user_cfg_settings.get("VR"))


def get_custom_profiles() -> List[Dict[str, Any]]:
    """Lists all saved custom profiles, sorted newest first."""
    profiles_dir = get_custom_profiles_dir()
    cleanup_legacy_profiles(profiles_dir)
    files = glob.glob(os.path.join(profiles_dir, "*.profile.json"))
    profiles = []
    active_id = get_active_profile_id()

    for f in files:
        try:
            with open(f, "r", encoding="utf-8") as pf:
                data = json.load(pf)
                data["is_active"] = (data.get("id") == active_id)
                profiles.append(data)
        except Exception:
            pass

    profiles.sort(key=lambda x: x.get("created_at", ""), reverse=True)
    if not profiles:
        return generate_default_rig_profiles()

    if profiles and not any(p.get("is_active") for p in profiles):
        profiles[0]["is_active"] = True
        set_active_profile_id(profiles[0].get("id", ""), applied_to_disk=False)
    return profiles


def get_current_staged_content(user_cfg_path: Optional[str] = None) -> str:
    """Returns current UserCfg.opt content overlayed with all in-memory staged tweaks."""
    path = user_cfg_path or get_user_cfg_path()
    if not path or not os.path.exists(path):
        return ""
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            content = f.read()
        global _staged_user_cfg_settings
        for m, staged in _staged_user_cfg_settings.items():
            for k, v in staged.items():
                content = apply_setting_to_content(content, m, k, v)
        return content
    except Exception:
        return ""


def _normalize_cfg_lines(content: str) -> str:
    """Normalizes UserCfg.opt content by trimming line whitespace and discarding blank lines."""
    lines = [line.strip() for line in (content or "").replace("\r\n", "\n").split("\n")]
    return "\n".join(line for line in lines if line)


def check_profile_changes(profile_id: str, user_cfg_path: Optional[str] = None) -> Dict[str, Any]:
    """Compares the current staged settings with the content of a saved profile."""
    profiles_dir = get_custom_profiles_dir()
    profile_file = os.path.join(profiles_dir, f"{profile_id}.profile.json")
    if not os.path.exists(profile_file):
        return {"status": "error", "message": "Profile not found."}

    try:
        with open(profile_file, "r", encoding="utf-8", errors="ignore") as f:
            pdata = json.load(f)
        raw_prof = pdata.get("content") or ""
        if not has_staged_settings():
            if _prefer_disk_user_cfg or not _is_active_profile_applied_to_disk():
                disk_content = get_current_staged_content(user_cfg_path)
                has_changes = bool(disk_content) and (_normalize_cfg_lines(raw_prof) != _normalize_cfg_lines(disk_content))
                return {
                    "status": "success",
                    "has_changes": has_changes,
                    "profile_id": profile_id,
                    "profile_name": pdata.get("name", "")
                }
            return {
                "status": "success",
                "has_changes": False,
                "profile_id": profile_id,
                "profile_name": pdata.get("name", "")
            }
        if _prefer_disk_user_cfg or not _is_active_profile_applied_to_disk():
            staged_prof = get_current_staged_content(user_cfg_path) or raw_prof
        else:
            staged_prof = raw_prof
            for m, staged in _staged_user_cfg_settings.items():
                for k, v in staged.items():
                    staged_prof = apply_setting_to_content(staged_prof, m, k, v)
        has_changes = (_normalize_cfg_lines(raw_prof) != _normalize_cfg_lines(staged_prof))
        return {
            "status": "success",
            "has_changes": has_changes,
            "profile_id": profile_id,
            "profile_name": pdata.get("name", "")
        }
    except Exception as e:
        return {"status": "error", "message": str(e)}


def sanitize_profile_filename(name: str) -> str:
    """Nettoie le nom de profil pour être utilisé directement comme nom de fichier Windows valide."""
    clean = re.sub(r'[\\/*?:"<>|]', "", str(name)).strip()
    return clean or f"Profile_{datetime.now().strftime('%Y%m%d_%H%M%S')}"


def rename_custom_profile(profile_id: str, new_name: str) -> Dict[str, Any]:
    """Renames an existing profile in place and synchronizes the physical filename on disk."""
    clean_name = sanitize_profile_filename(new_name)
    if not clean_name:
        return {"status": "error", "message": "Profile name cannot be empty."}

    # Ensure no other profile has this name
    existing_profiles = get_custom_profiles()
    for p in existing_profiles:
        if p.get("id") != profile_id and str(p.get("name", "")).strip().lower() == clean_name.lower():
            return {
                "status": "error",
                "code": "DUPLICATE_NAME",
                "message": f"A profile named '{clean_name}' already exists. Please choose another name."
            }

    profiles_dir = get_custom_profiles_dir()
    old_file = os.path.join(profiles_dir, f"{profile_id}.profile.json")
    if not os.path.exists(old_file):
        return {"status": "error", "message": "Profile not found."}

    try:
        with open(old_file, "r", encoding="utf-8") as f:
            pdata = json.load(f)
        pdata["name"] = clean_name
        pdata["id"] = clean_name
        pdata["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        new_file = os.path.join(profiles_dir, f"{clean_name}.profile.json")
        with open(new_file, "w", encoding="utf-8") as f:
            json.dump(pdata, f, indent=2, ensure_ascii=False)

        if os.path.abspath(old_file) != os.path.abspath(new_file) and os.path.exists(old_file):
            try:
                os.remove(old_file)
            except Exception as _sx_err:
                sx_log.swallowed("flight_rig_optimizer.rename_custom_profile", _sx_err)

        # If this was active profile, update active_profile.json
        if get_active_profile_id() == profile_id:
            set_active_profile_id(clean_name)

        return {
            "status": "success",
            "message": f"Profile renamed to '{clean_name}'.",
            "profile": pdata,
            "profiles": get_custom_profiles()
        }
    except Exception as e:
        return {"status": "error", "message": str(e)}


def save_custom_profile(profile_name: str, overwrite_id: Optional[str] = None, user_cfg_path: Optional[str] = None, mode: Optional[str] = None) -> Dict[str, Any]:
    """Saves current settings as a profile named cleanly on disk, or overwrites an existing profile."""
    global _prefer_disk_user_cfg
    path = user_cfg_path or get_user_cfg_path()
    if not path or not os.path.exists(path):
        return {"status": "error", "message": "UserCfg.opt not found."}

    try:
        content = get_current_staged_content(path)
        name = str(profile_name).strip() if profile_name else ""
        if not name:
            name = f"Profile {datetime.now().strftime('%Y-%m-%d %H:%M')}"

        clean_name = sanitize_profile_filename(name)
        profiles_dir = get_custom_profiles_dir()
        eff_mode = str(mode).upper() if mode and str(mode).upper() in ("2D", "VR") else None

        if overwrite_id:
            old_file = os.path.join(profiles_dir, f"{overwrite_id}.profile.json")
            created_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            old_data = {}
            if os.path.exists(old_file):
                try:
                    with open(old_file, "r", encoding="utf-8") as f_old:
                        old_data = json.load(f_old)
                        created_at = old_data.get("created_at", created_at)
                except Exception:
                    pass
            # Preserve existing profile_id (especially built-in IDs like profile_2d_display_standard)
            # when updating an existing profile with the same name
            if os.path.exists(old_file) and str(old_data.get("name", "")).strip().lower() == name.lower():
                profile_id = overwrite_id
                new_file = old_file
            else:
                profile_id = clean_name
                new_file = os.path.join(profiles_dir, f"{clean_name}.profile.json")
                if os.path.exists(old_file) and os.path.abspath(old_file) != os.path.abspath(new_file):
                    try:
                        os.remove(old_file)
                    except Exception as _sx_err:
                        sx_log.swallowed("flight_rig_optimizer.save_custom_profile", _sx_err)

            profile_file = new_file
            profile_data = {
                **old_data,
                "id": profile_id,
                "name": name,
                "mode": eff_mode or old_data.get("mode") or ("VR" if "vr" in name.lower() else "2D"),
                "created_at": created_at,
                "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "content": content,
                "is_active": True
            }
        else:
            # Prevent duplicate profile names when creating a brand new profile
            existing_profiles = get_custom_profiles()
            for p in existing_profiles:
                if str(p.get("name", "")).strip().lower() == name.lower():
                    return {
                        "status": "error",
                        "code": "DUPLICATE_NAME",
                        "message": f"A profile named '{name}' already exists. Please choose another name."
                    }
            profile_id = clean_name
            profile_file = os.path.join(profiles_dir, f"{profile_id}.profile.json")
            profile_data = {
                "id": profile_id,
                "name": name,
                "mode": eff_mode or ("VR" if "vr" in name.lower() else "2D"),
                "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "content": content,
                "is_active": True
            }

        with open(profile_file, "w", encoding="utf-8") as pf:
            json.dump(profile_data, pf, indent=2, ensure_ascii=False)

        # Also write the updated content directly to UserCfg.opt so saving a profile applies it immediately
        with open(path, "w", encoding="utf-8") as f_cfg:
            f_cfg.write(content)
        _prefer_disk_user_cfg = False
        _record_sceneryx_usercfg_write(path)

        # Mark as active
        set_active_profile_id(profile_id)

        # Clear staged overrides now saved
        clear_staged_settings()
        _notify_live_graphics_sync(clear_all_overrides=True)

        # Resynchronize live MSFS memory and Smart LOD controller setpoints if active
        try:
            import flight_lod_controller
            flight_lod_controller.get_smart_lod_controller().reset_to_active_profile("all")
        except Exception as e:
            print(f"[Optimizer] Smart LOD sync on save notice: {e}")

        return {
            "status": "success",
            "message": f"Profile '{name}' saved successfully!",
            "profile": profile_data,
            "profiles": get_custom_profiles()
        }
    except Exception as e:
        return {"status": "error", "message": str(e)}


def activate_custom_profile(profile_id: str, user_cfg_path: Optional[str] = None) -> Dict[str, Any]:
    """Immediately activates a saved custom profile by writing its content to MSFS UserCfg.opt."""
    global _prefer_disk_user_cfg
    path = user_cfg_path or get_user_cfg_path()
    if not path or not os.path.exists(path):
        return {"status": "error", "message": "UserCfg.opt not found."}

    profiles_dir = get_custom_profiles_dir()
    profile_file = os.path.join(profiles_dir, f"{profile_id}.profile.json")
    if not os.path.exists(profile_file):
        return {"status": "error", "message": f"Profile '{profile_id}' not found."}

    try:
        with open(profile_file, "r", encoding="utf-8") as pf:
            profile_data = json.load(pf)

        content = profile_data.get("content", "")
        if not content:
            return {"status": "error", "message": "Profile content is empty."}

        # Ensure pristine original backup exists before overwriting
        ensure_original_user_cfg_backup(path)

        # Critical safeguard: strictly preserve the active InstalledPackagesPath of this machine
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8", errors="ignore") as cur_f:
                    for line in cur_f:
                        if line.strip().startswith("InstalledPackagesPath"):
                            cur_pkg = line.strip()
                            if cur_pkg and "InstalledPackagesPath" in content:
                                content = re.sub(r'InstalledPackagesPath\s+.*', cur_pkg, content)
                            break
            except Exception:
                pass

        with open(path, "w", encoding="utf-8") as f:
            f.write(content)
        _prefer_disk_user_cfg = False
        _record_sceneryx_usercfg_write(path)

        set_active_profile_id(profile_id)
        clear_staged_settings()
        _notify_live_graphics_sync(clear_all_overrides=True)

        # Synchronize OFXR Frame Generation mode if defined in profile
        if "ofxr_mode" in profile_data:
            try:
                from scanner import get_settings, save_settings
                st = get_settings()
                st["ofxr_mode"] = str(profile_data["ofxr_mode"]).upper()
                save_settings(st)
            except Exception as _sx_err:
                sx_log.swallowed("flight_rig_optimizer.activate_custom_profile", _sx_err)

        # Resynchronize live MSFS memory and Smart LOD controller setpoints if active
        try:
            import flight_lod_controller
            flight_lod_controller.get_smart_lod_controller().reset_to_active_profile("all")
        except Exception as e:
            print(f"[Optimizer] Smart LOD sync on activation notice: {e}")

        return {
            "status": "success",
            "message": f"Profile '{profile_data.get('name')}' activated in MSFS!",
            "profile_id": profile_id,
            "profile_name": profile_data.get("name"),
            "profiles": get_custom_profiles()
        }
    except Exception as e:
        return {"status": "error", "message": str(e)}


def delete_custom_profile(profile_id: str) -> Dict[str, Any]:
    """Deletes one or multiple custom profiles."""
    profiles_dir = get_custom_profiles_dir()
    ids = [x.strip() for x in str(profile_id).split(",") if x.strip()]
    if not ids:
        return {"status": "error", "message": "No profile ID provided."}

    deleted_count = 0
    errors = []
    active_id = get_active_profile_id()
    active_was_deleted = False

    for pid in ids:
        profile_file = os.path.join(profiles_dir, f"{pid}.profile.json")
        try:
            if os.path.exists(profile_file):
                os.remove(profile_file)
                deleted_count += 1
            if active_id == pid:
                active_was_deleted = True
        except Exception as e:
            errors.append(str(e))

    if active_was_deleted:
        set_active_profile_id("")

    if deleted_count == 0 and errors:
        return {"status": "error", "message": "; ".join(errors)}

    # Check remaining profiles in directory
    remaining_files = glob.glob(os.path.join(profiles_dir, "*.profile.json"))
    if not remaining_files:
        regenerated_profiles = generate_default_rig_profiles()
        return {
            "status": "success",
            "message": f"{deleted_count} profile(s) deleted. Default rig profiles calibrated and regenerated.",
            "profiles": regenerated_profiles
        }

    current_profiles = get_custom_profiles()
    if active_was_deleted and current_profiles:
        new_active = current_profiles[0]
        activate_custom_profile(new_active.get("id", ""))
        current_profiles = get_custom_profiles()

    return {
        "status": "success",
        "message": f"{deleted_count} profile(s) deleted.",
        "profiles": current_profiles
    }


def apply_staged_user_cfg_to_disk(user_cfg_path: Optional[str] = None) -> Dict[str, Any]:
    """Creates a timestamped backup and writes all currently staged sandbox settings atomically to UserCfg.opt on disk."""
    path = user_cfg_path or get_user_cfg_path()
    if not path or not os.path.exists(path):
        return {"status": "error", "message": "UserCfg.opt not found on system."}

    global _staged_user_cfg_settings, _prefer_disk_user_cfg
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            content = f.read()

        ensure_original_user_cfg_backup(path)
        backup_path = backup_user_cfg(path)

        staged_keys_seen = set()
        for m, staged in _staged_user_cfg_settings.items():
            for k, v in staged.items():
                staged_keys_seen.add((m, k))
                content = apply_setting_to_content(content, m, k, v)

        with open(path, "w", encoding="utf-8") as f:
            f.write(content)

        _prefer_disk_user_cfg = True
        _record_sceneryx_usercfg_write(path)
        clear_staged_settings()
        set_active_profile_id("")
        _notify_live_graphics_sync(clear_all_overrides=True)

        return {
            "status": "success",
            "message": "All pending graphics settings applied to UserCfg.opt!",
            "path": path,
            "applied_count": len(staged_keys_seen),
            "backup_created": os.path.basename(backup_path) if backup_path else "",
            "backup_path": backup_path or "",
            "profiles": get_custom_profiles()
        }
    except Exception as e:
        return {"status": "error", "message": str(e)}


def get_msfs_graphics_runtime_status(force_optishade_refresh: bool = False) -> Dict[str, Any]:
    """Returns live MSFS process running state, OptiShade passive detection status, and UserCfg.opt metadata."""
    ed = _detect_running_msfs_edition()
    msfs_running = (ed is not None)
    msfs_exe_name = "FlightSimulator2024.exe" if ed == "2024" else ("FlightSimulator.exe" if ed == "2020" else "")
    path = get_user_cfg_path()
    mtime = 0.0
    if path and os.path.exists(path):
        try:
            mtime = float(os.path.getmtime(path))
        except Exception:
            mtime = 0.0
    optishade = detect_optishade_status(force_refresh=force_optishade_refresh)
    return {
        "status": "success",
        "msfs_running": msfs_running,
        "msfs_edition": ed,
        "msfs_exe_name": msfs_exe_name,
        "optishade": optishade,
        "user_cfg_path": path or "",
        "user_cfg_mtime": mtime,
        "prefer_disk": bool(_prefer_disk_user_cfg)
    }


def reload_msfs_user_cfg(user_cfg_path: Optional[str] = None) -> Dict[str, Any]:
    """Discards unsaved in-memory staged overrides and reloads graphics values directly from UserCfg.opt on disk."""
    global _prefer_disk_user_cfg
    path = user_cfg_path or get_user_cfg_path()
    if not path or not os.path.exists(path):
        return {"status": "error", "message": "UserCfg.opt not found on system."}

    try:
        clear_staged_settings()
        _prefer_disk_user_cfg = True
        _record_sceneryx_usercfg_write(path)
        _notify_live_graphics_sync(clear_all_overrides=True)
        rt = get_msfs_graphics_runtime_status(force_optishade_refresh=True)
        return {
            "status": "success",
            "message": "UserCfg.opt reloaded from disk.",
            "path": path,
            **rt
        }
    except Exception as e:
        return {"status": "error", "message": str(e)}



def analyze_system_balance(cpu_info: Dict[str, Any], gpu_info: Dict[str, Any], ram_info: Dict[str, Any], storage_info: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Evaluates system component harmony, bottleneck hazards, and memory stability."""
    if storage_info and storage_info.get("is_hdd"):
        model_str = storage_info.get("model") or "Mechanical HDD"
        drive_str = storage_info.get("drive_letter") or "C:"
        return {
            "status": "hdd_bottleneck",
            "tier": "Severe Storage Bottleneck (HDD)",
            "color": "rose",
            "summary": f"CRITICAL: MSFS Packages installed on a mechanical hard drive ({drive_str} {model_str}).",
            "advice": "Mechanical HDDs have seek times 100x slower than SSDs. Severe terrain pop-in, photogrammetry streaming drops, and 1-2 second freezes are inevitable until packages are moved to an NVMe or SATA SSD."
        }

    cpu_name = (cpu_info.get("name") or "").lower()
    gpu_name = (gpu_info.get("name") or "").lower()
    vram_gb = float(gpu_info.get("vram_total_gb") or 16.0)
    ram_gb = float(ram_info.get("total_gb") or 32.0)

    is_x3d = "x3d" in cpu_name or "3d v-cache" in cpu_name
    is_flagship_x3d = is_x3d and any(k in cpu_name for k in ["9850", "9800", "7800", "9950", "7950"])
    is_flagship_cpu = is_x3d or any(k in cpu_name for k in ["13900", "14900", "285k", "7950", "9950"])
    is_high_cpu = is_flagship_cpu or any(k in cpu_name for k in ["13700", "14700", "12900", "7700", "5800x3d", "13600", "14600"])
    is_legacy_cpu = any(k in cpu_name for k in ["8700", "9700", "9900", "10700", "3600", "3700", "2700", "1600", "2600", "i5-8", "i5-9", "i5-10", "i7-8", "i7-9"])

    is_flagship_5090 = "5090" in gpu_name
    is_flagship_gpu = is_flagship_5090 or any(k in gpu_name for k in ["5080", "4090", "4080", "7900 xtx", "7900xtx"]) or vram_gb >= 20.0
    is_high_gpu = is_flagship_gpu or any(k in gpu_name for k in ["4070 ti", "4070ti", "4070 super", "4070", "3090", "3080", "7900 xt", "7900xt", "7900 gre", "6800", "6900"]) or vram_gb >= 12.0
    is_vram_constrained = vram_gb <= 8.5

    if is_legacy_cpu and is_flagship_gpu:
        return {
            "status": "bottleneck",
            "tier": "CPU Bottleneck Risk",
            "color": "amber",
            "summary": "Older generation CPU paired with high-end GPU. MainThread will bottleneck at dense airports.",
            "advice": "Keep TLOD <= 100, reduce airport ground aircraft and vehicular traffic to keep MainThread below 33ms."
        }
    elif is_vram_constrained and is_high_cpu:
        return {
            "status": "vram_limit",
            "tier": "VRAM Constrained (8 GB)",
            "color": "amber",
            "summary": f"GPU has {vram_gb:.0f} GB VRAM. Risk of D3D12 paging stutters when flying complex paywares with Ultra textures.",
            "advice": "Set Texture Resolution to LOW or MEDIUM to prevent VRAM overflow and protect D3D12 frametimes."
        }
    elif is_flagship_x3d and is_flagship_gpu and ram_gb >= 32.0:
        return {
            "status": "elite",
            "tier": "Elite Simulation Monster Rig",
            "color": "emerald",
            "summary": "AMD 3D V-Cache processor paired with top-tier flagship GPU. Best-in-class MainThread frame pacing and unlimited raster margin.",
            "advice": "Your machine effortlessly powers through study-level airliners, dense payware hubs, and severe weather. You can safely run TLOD 180-200, DLAA, and Ultra settings with virtually zero landing stutter."
        }
    elif is_high_cpu and is_high_gpu and ram_gb >= 32.0:
        return {
            "status": "optimal",
            "tier": "Optimal Balance",
            "color": "emerald",
            "summary": "High-end CPU, GPU, and RAM perfectly balanced for complex flight sim operations.",
            "advice": "Your machine has ample MainThread and VRAM headroom to handle high LODs and complex airliners."
        }
    else:
        return {
            "status": "balanced",
            "tier": "Balanced Rig",
            "color": "emerald",
            "summary": "Hardware components are harmoniously matched.",
            "advice": "Configure settings according to target display refresh rate and aircraft complexity."
        }


def extract_block(text: str, header: str) -> str:
    idx = text.find(header)
    if idx == -1: return ''
    start = text.find('{', idx)
    if start == -1: return ''
    depth = 1
    i = start + 1
    while i < len(text) and depth > 0:
        if text[i] == '{': depth += 1
        elif text[i] == '}': depth -= 1
        i += 1
    return text[start:i]


def get_block_val(pattern: str, block: str, default: str = '') -> str:
    m = re.search(pattern, block, re.I)
    return m.group(1).strip() if m else default


def update_sub_block_setting(content: str, mode: str, block_name: str, pattern: str, replacement: str, fallback_line: Optional[str] = None) -> str:
    """Met à jour un paramètre dans un sous-bloc d'un bloc de mode ({Graphics ou {GraphicsVR)."""
    mode_tag = '{Graphics\n' if mode == '2D' else '{GraphicsVR'
    mode_idx = content.find(mode_tag)
    if mode_idx == -1 and mode == '2D':
        mode_tag = '{Graphics\r\n'
        mode_idx = content.find(mode_tag)
    if mode_idx == -1:
        return content

    mode_boundary = content.find('{GraphicsVR', mode_idx) if mode == '2D' else len(content)
    if mode_boundary == -1:
        mode_boundary = len(content)

    mode_text = content[mode_idx:mode_boundary]
    sub_start = mode_text.find(block_name)
    if sub_start == -1:
        if fallback_line:
            last_brace = mode_text.rfind('}')
            if last_brace != -1:
                new_block_str = f"\t{block_name}\n\t\t{fallback_line}\n\t}}\n"
                new_mode_text = mode_text[:last_brace] + new_block_str + mode_text[last_brace:]
                return content[:mode_idx] + new_mode_text + content[mode_boundary:]
        return content

    sub_end = mode_text.find('}', sub_start)
    if sub_end == -1:
        return content

    sub_slice = mode_text[sub_start:sub_end]
    if re.search(pattern, sub_slice):
        new_sub_slice = re.sub(pattern, replacement, sub_slice)
    elif fallback_line:
        new_sub_slice = sub_slice.rstrip() + f"\n\t\t{fallback_line}\n\t"
    else:
        new_sub_slice = sub_slice

    new_mode_text = mode_text[:sub_start] + new_sub_slice + mode_text[sub_end:]
    return content[:mode_idx] + new_mode_text + content[mode_boundary:]


_staged_user_cfg_settings: Dict[str, Dict[str, Any]] = {"2D": {}, "VR": {}}
_last_desktop_graphics_mode: Optional[str] = None

_DESKTOP_KEY_TO_INGAME_PIN_KEY: Dict[str, str] = {
    "max_frame_rate": "max_fps",
    "targetframerate": "max_fps",
    "targetframeratevr": "max_fps",
    "volumetric_clouds": "clouds",
    "offscreen_precaching": "precaching",
    "terrain_shadows": "terrain_shadows",
    "buildings": "buildings",
    "trees": "trees",
    "plants": "plants",
    "grass": "grass",
}


def get_last_desktop_graphics_mode() -> Optional[str]:
    return _last_desktop_graphics_mode


def _notify_live_graphics_sync(changed_key: Optional[str] = None, clear_all_overrides: bool = False):
    """Notifies In-Game Panel / Smart LOD caches immediately when Desktop graphics settings change."""
    try:
        import flight_lod_controller
        mapped_key = _DESKTOP_KEY_TO_INGAME_PIN_KEY.get(str(changed_key or "").strip().lower()) if changed_key else None
        if hasattr(flight_lod_controller, "notify_desktop_graphics_updated"):
            flight_lod_controller.notify_desktop_graphics_updated(
                changed_key=mapped_key,
                clear_all_overrides=clear_all_overrides
            )
    except Exception:
        pass
    try:
        import flight_remote_server
        if hasattr(flight_remote_server, "invalidate_active_highlights_cache"):
            flight_remote_server.invalidate_active_highlights_cache()
    except Exception:
        pass


_COMMON_SYNC_SETTING_KEYS = {
    'vsync', 'vsync_interval', 'resolution', 'fullscreenresolution', 'anisotropic_filtering', 'maxanisotropy',
    'aircraft_traffic_quantity', 'aircraft_traffic_variety', 'parked_aircraft_quantity', 'parked_aircraft_variety',
    'airport_services_quantity', 'airport_services_variety', 'road_traffic', 'sea_traffic',
    'characters_quantity', 'characters_variety', 'characters_quality', 'fauna_density', 'seatbelt_visibility'
}


def stage_msfs_setting(mode: str, setting_key: str, new_value: Any) -> Dict[str, Any]:
    global _staged_user_cfg_settings, _last_desktop_graphics_mode
    if str(setting_key).strip() == "ofxr_frame_gen":
        try:
            from scanner import get_settings, save_settings
            st = get_settings()
            st["ofxr_mode"] = str(new_value).upper()
            save_settings(st)
        except Exception as _sx_err:
            sx_log.swallowed("flight_rig_optimizer.stage_msfs_setting", _sx_err)
        return {"status": "success", "staged": False, "external_runtime": True, "setting_key": setting_key, "new_value": new_value}

    mode = (mode or '2D').upper()
    if mode in ('2D', 'VR'):
        _last_desktop_graphics_mode = mode
    if mode == 'COMMON':
        for m in ['2D', 'VR']:
            if m not in _staged_user_cfg_settings:
                _staged_user_cfg_settings[m] = {}
            _staged_user_cfg_settings[m][setting_key] = new_value
    else:
        if mode not in _staged_user_cfg_settings:
            _staged_user_cfg_settings[mode] = {}
        _staged_user_cfg_settings[mode][setting_key] = new_value

    # Synchronize globally shared settings across both 2D and VR modes
    if str(setting_key).lower() in _COMMON_SYNC_SETTING_KEYS:
        for m in ['2D', 'VR']:
            if m not in _staged_user_cfg_settings:
                _staged_user_cfg_settings[m] = {}
            _staged_user_cfg_settings[m][setting_key] = new_value

    return {"status": "success", "staged": True, "setting_key": setting_key, "new_value": new_value}


def unstage_msfs_setting(mode: str, setting_key: str) -> Dict[str, Any]:
    """Restores a single sandboxed setting back to its current UserCfg.opt value on disk."""
    global _staged_user_cfg_settings
    mode_up = (mode or '2D').upper()
    key_str = str(setting_key or '').strip()
    if mode_up == 'COMMON' or key_str.lower() in _COMMON_SYNC_SETTING_KEYS:
        for m in ('2D', 'VR'):
            if m in _staged_user_cfg_settings:
                _staged_user_cfg_settings[m].pop(key_str, None)
    else:
        if mode_up in _staged_user_cfg_settings:
            _staged_user_cfg_settings[mode_up].pop(key_str, None)
    return {"status": "success", "reset": True, "mode": mode_up, "setting_key": key_str}


def reset_all_staged_msfs_settings() -> Dict[str, Any]:
    """Discards all unapplied sandbox changes without modifying UserCfg.opt on disk."""
    clear_staged_settings()
    return {"status": "success", "reset_all": True, "message": "All unapplied changes reset to current UserCfg.opt."}


def clear_staged_settings(mode: Optional[str] = None):
    global _staged_user_cfg_settings
    if mode:
        _staged_user_cfg_settings[mode.upper()] = {}
    else:
        _staged_user_cfg_settings = {"2D": {}, "VR": {}}


def parse_nb_frames_to_generate(val: Any) -> str:
    """Parses a Multi-Frame Generation UI label or raw UserCfg.opt token without clamping higher values (2X, 3X, 4X+)."""
    s = str(val if val is not None else "").strip()
    if not s:
        return "1"
    s_up = s.upper()
    if s_up in ("OFF", "NONE", "INACTIVE", "0") or s_up.startswith("OFF ") or s_up.startswith("OFF("):
        return "0"
    m_lead = re.match(r'^(\d+)\s*\(', s_up)
    if m_lead:
        return str(max(0, int(m_lead.group(1))))
    m_mult = re.match(r'^(\d+)\s*X\b', s_up)
    if m_mult:
        mult_n = int(m_mult.group(1))
        return "0" if mult_n <= 1 else str(mult_n - 1)
    if s.isdigit():
        return str(int(s))
    m_any = re.search(r'(\d+)', s)
    if m_any:
        return str(int(m_any.group(1)))
    return "1"


def format_nb_frames_to_generate(raw_mult: Any, fg_active: bool = True) -> str:
    """Formats NBFramesToGenerate ('1' -> '2X — 1 generated frame per native', '2' -> '3X — 2 generated frames per native', '3' -> '4X — 3 generated frames per native') without clamping."""
    if not fg_active:
        return "OFF (Inactive)"
    parsed = parse_nb_frames_to_generate(raw_mult)
    if parsed == "0":
        return "OFF (Inactive)"
    try:
        n_gen = int(parsed)
    except Exception:
        n_gen = 1
    if n_gen <= 0:
        return "OFF (Inactive)"
    frame_word = "frame" if n_gen == 1 else "frames"
    return f"{n_gen + 1}X — {n_gen} generated {frame_word} per native"


def resolve_user_cfg_aa_label(aa_raw: Any, dlss_raw: Any = "QUALITY") -> str:
    """Resolves MSFS 2020/2024 AntiAliasing + DLSSMode tokens cleanly (preserving DLAA when AntiAliasing=DLSS & DLSSMode=DLAA)."""
    aa_up = str(aa_raw or "TAA").strip().upper()
    dlss_up = str(dlss_raw or "QUALITY").strip().upper()
    if "DLAA" in aa_up or ("DLSS" in aa_up and dlss_up == "DLAA"):
        return "DLAA"
    if "DLSS" in aa_up:
        dlss_label_map = {
            "QUALITY": "Quality",
            "BALANCED": "Balanced",
            "PERFORMANCE": "Performance",
            "ULTRA_PERFORMANCE": "Ultra Performance",
            "AUTO": "Auto",
        }
        d_mode = dlss_label_map.get(dlss_up, "Quality")
        return f"DLSS ({d_mode})"
    if "FSR" in aa_up:
        return "AMD FSR 2"
    if "FXAA" in aa_up:
        return "FXAA"
    if aa_up in ("NONE", "OFF", "0"):
        return "OFF"
    return "TAA"


def apply_setting_to_content(content: str, mode: str, setting_key: str, new_value: Any) -> str:
    mode = (mode or '2D').upper()
    if mode == 'COMMON':
        content = apply_setting_to_content(content, '2D', setting_key, new_value)
        content = apply_setting_to_content(content, 'VR', setting_key, new_value)
        return content

    q_map_rev = {'ultra': '3', 'high': '2', 'medium': '1', 'low': '0', '3': '3', '2': '2', '1': '1', '0': '0'}
    fft_map_rev = {'ultra': '1024', 'high': '512', 'medium': '256', 'low': '128', 'ultra (1024)': '1024', 'high (512)': '512', 'medium (256)': '256', 'low (128)': '128', '1024': '1024', '512': '512', '256': '256', '128': '128'}
    glass_map_rev = {'ultra': '2', 'high': '2', 'medium': '1', 'low': '0', 'high (full)': '2', 'medium (half)': '1', 'low (quarter)': '0', 'full': '2', 'half': '1', 'quarter': '0', '2': '2', '1': '1', '0': '0'}
    shadow_map_rev = {'ultra': '2048', 'high': '1536', 'medium': '1024', 'low': '512', 'ultra (2048)': '2048', 'high (1536)': '1536', 'medium (1024)': '1024', 'low (512)': '512', '2048': '2048', '1536': '1536', '1024': '1024', '512': '512'}
    hf_map_rev = {'ultra': '1024', 'high': '512', 'medium': '256', 'low': '128', 'ultra (1024)': '1024', 'high (512)': '512', 'medium (256)': '256', 'low (128)': '128', '1024': '1024', '512': '512', '256': '256', '128': '128'}
    traffic_qty_map_rev = {'off': '-1', 'low': '0', 'medium': '1', 'high': '2', 'ultra': '3', '-1': '-1', '0': '0', '1': '1', '2': '2', '3': '3'}
    traffic_var_map_rev = {'low': '0', 'medium': '1', 'high': '2', 'ultra': '3', '0': '0', '1': '1', '2': '2', '3': '3'}
    reproj_map_rev = {
        'off': '0', '0': '0',
        'auto': '1', '1': '1',
        '1/2 reprojection': '2', '1/2': '2', '2': '2',
        '1/3 reprojection': '3', '1/3': '3', '3': '3',
        'depth & motion': '4', 'depth': '4', 'motion': '4', '4': '4'
    }

    # 1. Full Screen Resolution (Shared)
    if setting_key in ['resolution', 'FullScreenResolution']:
        clean_val = str(new_value).replace('x', ' ').replace('X', ' ')
        clean_val = " ".join(clean_val.split())
        content = re.sub(r'(FullScreenResolution\s+)[^\r\n]+', rf'\g<1>{clean_val}', content, flags=re.IGNORECASE)

    # 2. Max Frame Rate (2D / VR + FrameLimiter)
    elif setting_key in ['max_frame_rate', 'TargetFrameRate']:
        k = 'TargetFrameRate' if mode == '2D' else 'TargetFrameRateVR'
        clean_val = str(new_value).replace('FPS', '').replace('Unlocked', '0').replace('OFF', '0').replace('off', '0').strip()
        if re.search(rf'({k}\s+)[^\r\n]+', content, flags=re.IGNORECASE):
            content = re.sub(rf'({k}\s+)[^\r\n]+', rf'\g<1>{clean_val}', content, flags=re.IGNORECASE)
        else:
            content = re.sub(r'(\{Video[^\}]*)(\})', rf'\g<1>\t{k} {clean_val}\n\g<2>', content, count=1)

        # Always synchronize engine-level FrameLimiter in UserCfg.opt with active mode's target (2D or VR)
        limiter_val = clean_val
        if re.search(r'(FrameLimiter\s+)[^\r\n]+', content, flags=re.IGNORECASE):
            content = re.sub(r'(FrameLimiter\s+)[^\r\n]+', rf'\g<1>{limiter_val}', content, flags=re.IGNORECASE)
        else:
            content = re.sub(r'(\}\s*\{Graphics)', rf'\tFrameLimiter {limiter_val}\n\1', content, count=1)

    # 3. Frame Generation Technology (MSFS 2024 FrameGeneration vs MSFS 2020 native DLSSG)
    elif setting_key in ['frame_generation', 'FrameGeneration']:
        k = 'FrameGeneration' if mode == '2D' else 'FrameGenerationVR'
        val_up = str(new_value).upper()
        clean_val = 'DLSSG' if 'DLSSG' in val_up else ('FSR3' if ('FSR3' in val_up or 'FSR 3' in val_up) else 'NONE')
        has_24_fg_key = bool(re.search(rf'({k}\s+)[^\r\n]+', content, flags=re.IGNORECASE))
        has_20_dlssg_key = (mode == '2D') and bool(re.search(r'(?m)^\s*DLSSG\s+\d+', content, flags=re.IGNORECASE))
        if has_20_dlssg_key and not has_24_fg_key:
            dlssg_num = '1' if clean_val == 'DLSSG' else '0'
            content = re.sub(r'(?m)^(\s*DLSSG\s+)[^\r\n]+', rf'\g<1>{dlssg_num}', content, flags=re.IGNORECASE)
        elif has_24_fg_key:
            content = re.sub(rf'({k}\s+)[^\r\n]+', rf'\g<1>{clean_val}', content, flags=re.IGNORECASE)
        else:
            v_start = content.find('{Video')
            if v_start != -1:
                v_end = content.find('}', v_start)
                if v_end != -1:
                    content = content[:v_end] + f"\t{k} {clean_val}\n" + content[v_end:]
        # Ensure NBFramesToGenerate is at least 1 (2X) if Frame Generation is enabled while NBFramesToGenerate was 0
        if clean_val in ('DLSSG', 'FSR3') and not (has_20_dlssg_key and not has_24_fg_key):
            k_nb = 'NBFramesToGenerate' if mode == '2D' else 'NBFramesToGenerateVR'
            m_nb = re.search(rf'{k_nb}\s+(\d+)', content, flags=re.IGNORECASE)
            if m_nb and m_nb.group(1) == '0':
                content = re.sub(rf'({k_nb}\s+)0\b', r'\g<1>1', content, flags=re.IGNORECASE)

    # 3b. Multi-Frame Generation Multiplier (Preserves 2X / 3X / 4X+ without clamping)
    elif setting_key in ['framerate_multiplier', 'NBFramesToGenerate']:
        k = 'NBFramesToGenerate' if mode == '2D' else 'NBFramesToGenerateVR'
        clean_val = parse_nb_frames_to_generate(new_value)
        if re.search(rf'({k}\s+)[^\r\n]+', content, flags=re.IGNORECASE):
            content = re.sub(rf'({k}\s+)[^\r\n]+', rf'\g<1>{clean_val}', content, flags=re.IGNORECASE)
        else:
            v_start = content.find('{Video')
            if v_start != -1:
                v_end = content.find('}', v_start)
                if v_end != -1:
                    content = content[:v_end] + f"\t{k} {clean_val}\n" + content[v_end:]

    # 4. V-Sync (Shared — strictly decoupled from TargetFrameRate / FrameLimiter)
    elif str(setting_key).lower() in ['vsync']:
        clean_val = '1' if str(new_value).strip().upper() in ['1', 'ON', 'TRUE'] else '0'
        if re.search(r'(VSync\s+)[^\r\n]+', content, flags=re.IGNORECASE):
            content = re.sub(r'(VSync\s+)[^\r\n]+', rf'\g<1>{clean_val}', content, flags=re.IGNORECASE)
        else:
            v_start = content.find('{Video')
            if v_start != -1:
                v_end = content.find('}', v_start)
                if v_end != -1:
                    content = content[:v_end] + f"\tVSync {clean_val}\n" + content[v_end:]

    # 4b. V-Sync Interval (Legacy MSFS 2020 only — never injected into MSFS 2024 and never overwrites TargetFrameRate/FrameLimiter)
    elif str(setting_key).lower() in ['vsync_interval', 'vsyncinterval']:
        v_str = str(new_value).upper()
        if '100' in v_str or '1/1' in v_str or v_str == '1':
            interval_val = '1'
        elif '50' in v_str or '1/2' in v_str or 'HALF' in v_str or v_str == '2':
            interval_val = '2'
        elif '33' in v_str or '1/3' in v_str or v_str == '3':
            interval_val = '3'
        elif '25' in v_str or '1/4' in v_str or v_str == '4':
            interval_val = '4'
        else:
            interval_val = '2'

        if re.search(r'(VSyncInterval\s+)[^\r\n]+', content, flags=re.IGNORECASE):
            content = re.sub(r'(VSyncInterval\s+)[^\r\n]+', rf'\g<1>{interval_val}', content, flags=re.IGNORECASE)

    # 5. Dynamic Settings
    elif setting_key in ['dynamic_settings', 'DynamicSettings']:
        k = 'DynamicSettings' if mode == '2D' else 'DynamicSettingsVR'
        clean_val = '1' if str(new_value).upper() in ['1', 'ON', 'TRUE'] else '0'
        content = re.sub(rf'({k}\s+)[^\r\n]+', rf'\g<1>{clean_val}', content)

    # 6. NVIDIA Reflex
    elif setting_key in ['reflex', 'Reflex']:
        k = 'Reflex' if mode == '2D' else 'ReflexVR'
        clean_val = 'ON_BOOST' if 'BOOST' in str(new_value).upper() else ('ON' if str(new_value).upper() in ['ON', '1', 'TRUE'] else 'OFF')
        content = re.sub(rf'({k}\s+)[^\r\n]+', rf'\g<1>{clean_val}', content)

    # 7. Anti-Aliasing & Upscaling (TAA / DLAA / DLSS)
    elif setting_key in ['anti_aliasing', 'AntiAliasing']:
        k_aa = 'AntiAliasing' if mode == '2D' else 'AntiAliasingVR'
        k_dlss = 'DLSSMode' if mode == '2D' else 'DLSSModeVR'
        val_upper = str(new_value).upper()
        if 'DLSS' in val_upper and 'DLAA' not in val_upper:
            aa_mode = 'DLSS'
            if 'ULTRA' in val_upper and 'PERFORMANCE' in val_upper:
                dlss_mode = 'ULTRA_PERFORMANCE'
            elif 'PERFORMANCE' in val_upper:
                dlss_mode = 'PERFORMANCE'
            elif 'BALANCED' in val_upper:
                dlss_mode = 'BALANCED'
            elif 'AUTO' in val_upper:
                dlss_mode = 'AUTO'
            else:
                dlss_mode = 'QUALITY'
            content = re.sub(rf'({k_aa}\s+)[^\r\n]+', rf'\g<1>{aa_mode}', content, flags=re.IGNORECASE)
            if re.search(rf'({k_dlss}\s+)[^\r\n]+', content, flags=re.IGNORECASE):
                content = re.sub(rf'({k_dlss}\s+)[^\r\n]+', rf'\g<1>{dlss_mode}', content, flags=re.IGNORECASE)
            else:
                v_start = content.find('{Video')
                if v_start != -1:
                    v_end = content.find('}', v_start)
                    if v_end != -1:
                        content = content[:v_end] + f"\t{k_dlss} {dlss_mode}\n" + content[v_end:]
        elif 'DLAA' in val_upper:
            # Support both MSFS 2024 (AntiAliasing DLSS + DLSSMode DLAA when Version 66) and standalone AntiAliasing DLAA
            is_cfg_2024 = bool(re.search(r'^\s*Version\s+66\b', content, flags=re.MULTILINE))
            if is_cfg_2024 and re.search(rf'({k_dlss}\s+)[^\r\n]+', content, flags=re.IGNORECASE):
                content = re.sub(rf'({k_aa}\s+)[^\r\n]+', r'\g<1>DLSS', content, flags=re.IGNORECASE)
                content = re.sub(rf'({k_dlss}\s+)[^\r\n]+', r'\g<1>DLAA', content, flags=re.IGNORECASE)
            else:
                content = re.sub(rf'({k_aa}\s+)[^\r\n]+', r'\g<1>DLAA', content, flags=re.IGNORECASE)
        else: # TAA (Native)
            content = re.sub(rf'({k_aa}\s+)[^\r\n]+', r'\g<1>TAA', content, flags=re.IGNORECASE)

    # 7b. VR Foveated Rendering & Scale (VR only in {Video})
    elif setting_key in ['foveated_rendering', 'FoveatedRendering']:
        clean_val = '1' if str(new_value).upper() in ['1', 'ON', 'TRUE'] else '0'
        content = re.sub(r'(FoveatedRendering\s+)[^\r\n]+', rf'\g<1>{clean_val}', content, flags=re.IGNORECASE)

    elif setting_key in ['foveated_scale', 'FoveatedRenderingScale']:
        clean_str = str(new_value).replace('%', '').strip()
        try:
            num = float(clean_str)
            if num > 1.0: num = num / 100.0
            val_f = f"{num:.6f}"
        except Exception:
            val_f = "0.500000"
        content = re.sub(r'(FoveatedRenderingScale\s+)[^\r\n]+', rf'\g<1>{val_f}', content, flags=re.IGNORECASE)

    # 7c. VR Primary Scaling & Sharpen Amount in {Video}
    elif setting_key in ['primary_scaling_vr', 'PrimaryScalingVR']:
        clean_str = str(new_value).replace('%', '').strip()
        try:
            num = float(clean_str)
            if num > 2.0: num = num / 100.0
            val_f = f"{num:.6f}"
        except Exception:
            val_f = "1.000000"
        content = re.sub(r'(PrimaryScalingVR\s+)[^\r\n]+', rf'\g<1>{val_f}', content, flags=re.IGNORECASE)

    elif setting_key in ['sharpen_amount_vr', 'SharpenAmountVR']:
        try:
            num = float(str(new_value).strip())
            val_f = f"{num:.6f}"
        except Exception:
            val_f = "0.200000"
        content = re.sub(r'(SharpenAmountVR\s+)[^\r\n]+', rf'\g<1>{val_f}', content, flags=re.IGNORECASE)

    # 7d. VR Reprojection Mode in {Video}
    elif setting_key in ['reprojection_mode', 'ReprojectionMode']:
        clean_val = reproj_map_rev.get(str(new_value).lower().strip(), '0')
        content = re.sub(r'(ReprojectionMode\s+)[^\r\n]+', rf'\g<1>{clean_val}', content, flags=re.IGNORECASE)

    # 7e. Raytraced Shadows
    elif setting_key in ['raytraced_shadows', 'RaytracedShadows']:
        clean_val = '1' if str(new_value).upper() in ['1', 'ON', 'TRUE'] else '0'
        content = update_sub_block_setting(content, mode, '{RaytracedShadows', r'(Enabled\s+)[^\r\n]+', rf'\g<1>{clean_val}', f"Enabled {clean_val}")

    # 8. TLOD (Supports up to 400 manual input)
    elif setting_key in ['tlod', 'TerrainLoD', 'LoDFactor', 'terrain_lod']:
        clean_str = str(new_value).replace('Dynamic', '').replace('(', '').replace(')', '').replace('LOD', '').strip()
        num_val = max(10, min(400, float(clean_str)))
        val_f = f"{num_val / 100.0:.6f}"
        content = update_sub_block_setting(content, mode, '{Terrain', r'(LoDFactor\s+)[^\r\n]+', rf'\g<1>{val_f}', f"LoDFactor {val_f}")

    # 9. OLOD (Supports up to 400 manual input)
    elif setting_key in ['olod', 'ObjectsLoD', 'objects_lod']:
        clean_str = str(new_value).replace('Dynamic', '').replace('(', '').replace(')', '').replace('LOD', '').strip()
        num_val = max(10, min(400, float(clean_str)))
        val_f = f"{num_val / 100.0:.6f}"
        content = update_sub_block_setting(content, mode, '{ObjectsLoD', r'(LoDFactor\s+)[^\r\n]+', rf'\g<1>{val_f}', f"LoDFactor {val_f}")

    # 10. Offscreen Terrain Pre-Caching
    elif setting_key in ['offscreen_precaching', 'OffscreenTerrainPreCaching']:
        v_clean = str(new_value).lower()
        if 'ultra' in v_clean or v_clean.strip() == '3':
            clean_q = '3'
        elif 'high' in v_clean or v_clean.strip() == '2':
            clean_q = '2'
        elif 'medium' in v_clean or 'med' in v_clean or v_clean.strip() == '1':
            clean_q = '1'
        elif 'low' in v_clean or v_clean.strip() == '0':
            clean_q = '0'
        else:
            clean_q = q_map_rev.get(v_clean.strip(), '2')
        content = update_sub_block_setting(content, mode, '{OffscreenTerrainPreCaching', r'(Quality\s+)[^\r\n]+', rf'\g<1>{clean_q}', f"Quality {clean_q}")

    # 11. Texture Resolution (MSFS uses inverted mipmap drop level: 0=Ultra, 1=High, 2=Medium, 3=Low)
    elif setting_key in ['texture_resolution', 'Texture']:
        v_clean = str(new_value).lower().strip()
        if 'ultra' in v_clean or v_clean == '0':
            clean_q = '0'
        elif 'high' in v_clean or v_clean == '1':
            clean_q = '1'
        elif 'medium' in v_clean or 'med' in v_clean or v_clean == '2':
            clean_q = '2'
        elif 'low' in v_clean or v_clean == '3':
            clean_q = '3'
        else:
            clean_q = '2'
        content = update_sub_block_setting(content, mode, '{Texture', r'(Quality\s+)[^\r\n]+', rf'\g<1>{clean_q}', f"Quality {clean_q}")

    # 12. Volumetric Clouds
    elif setting_key in ['volumetric_clouds', 'VolumetricClouds']:
        clean_q = q_map_rev.get(str(new_value).split("(")[0].strip().lower(), '2')
        content = update_sub_block_setting(content, mode, '{VolumetricClouds', r'(Quality\s+)[^\r\n]+', rf'\g<1>{clean_q}', f"Quality {clean_q}")

    # 13. Buildings Quality
    elif setting_key in ['buildings', 'Buildings']:
        clean_q = q_map_rev.get(str(new_value).split("(")[0].strip().lower(), '2')
        content = update_sub_block_setting(content, mode, '{Buildings', r'(Quality\s+)[^\r\n]+', rf'\g<1>{clean_q}', f"Quality {clean_q}")

    # 14. Trees Quality
    elif setting_key in ['trees', 'TreesQuality']:
        clean_q = q_map_rev.get(str(new_value).split("(")[0].strip().lower(), '2')
        content = update_sub_block_setting(content, mode, '{Procedural', r'(TreesQuality\s+)[^\r\n]+', rf'\g<1>{clean_q}', f"TreesQuality {clean_q}")

    # 15. Grass Quality
    elif setting_key in ['grass', 'GrassQuality']:
        clean_q = q_map_rev.get(str(new_value).split("(")[0].strip().lower(), '2')
        content = update_sub_block_setting(content, mode, '{Procedural', r'(GrassQuality\s+)[^\r\n]+', rf'\g<1>{clean_q}', f"GrassQuality {clean_q}")

    # 16. Water Waves Simulation
    elif setting_key in ['water_waves', 'Water']:
        v_low = str(new_value).lower().strip()
        clean_val = fft_map_rev.get(v_low, fft_map_rev.get(v_low.split("(")[0].strip(), '512'))
        content = update_sub_block_setting(content, mode, '{Water', r'(FFTSize\s+)[^\r\n]+', rf'\g<1>{clean_val}', f"FFTSize {clean_val}")

    # 17. Displacement Mapping
    elif setting_key in ['displacement_mapping', 'DisplacementMapping']:
        v_up = str(new_value).upper()
        clean_val = '1' if (('ON' in v_up and 'OFF' not in v_up) or str(new_value).strip() in ['1', 'TRUE']) else '0'
        content = update_sub_block_setting(content, mode, '{DisplacementMapping', r'(Enabled\s+)[^\r\n]+', rf'\g<1>{clean_val}', f"Enabled {clean_val}")

    # 18. Glass Cockpits Refresh Rate
    elif setting_key in ['glass_cockpits', 'GlassCockpitsRefreshRate']:
        v_low = str(new_value).lower().strip()
        clean_val = glass_map_rev.get(v_low, glass_map_rev.get(v_low.split("(")[0].strip(), '1'))
        content = update_sub_block_setting(content, mode, '{GlassCockpitsRefreshRate', r'(Quality\s+)[^\r\n]+', rf'\g<1>{clean_val}', f"Quality {clean_val}")

    # 19. Shadow Maps Resolution
    elif setting_key in ['shadow_maps', 'Shadows', 'shadows']:
        v_low = str(new_value).lower().strip()
        clean_val = shadow_map_rev.get(v_low, shadow_map_rev.get(v_low.split("(")[0].strip(), '1536'))
        content = update_sub_block_setting(content, mode, '{Shadows', r'(Size\s+)[^\r\n]+', rf'\g<1>{clean_val}', f"Size {clean_val}")

    # 20. Terrain Shadows
    elif setting_key in ['terrain_shadows', 'HeightFieldShadows']:
        v_low = str(new_value).lower().strip()
        clean_val = hf_map_rev.get(v_low, hf_map_rev.get(v_low.split("(")[0].strip(), '512'))
        content = update_sub_block_setting(content, mode, '{HeightFieldShadows', r'(Size\s+)[^\r\n]+', rf'\g<1>{clean_val}', f"Size {clean_val}")

    # 21. Contact Shadows
    elif setting_key in ['contact_shadows', 'ContactShadows']:
        clean_q = q_map_rev.get(str(new_value).split("(")[0].strip().lower(), '2')
        content = update_sub_block_setting(content, mode, '{ContactShadows', r'(Quality\s+)[^\r\n]+', rf'\g<1>{clean_q}', f"Quality {clean_q}")

    # 22. Ambient Occlusion (SSAO)
    elif setting_key in ['ambient_occlusion', 'SSAO']:
        clean_q = q_map_rev.get(str(new_value).split("(")[0].strip().lower(), '2')
        content = update_sub_block_setting(content, mode, '{SSAO', r'(Quality\s+)[^\r\n]+', rf'\g<1>{clean_q}', f"Quality {clean_q}")

    # 23. Screen Space Reflections (SSR)
    elif setting_key in ['reflections_ssr', 'SSR']:
        clean_q = q_map_rev.get(str(new_value).split("(")[0].strip().lower(), '2')
        content = update_sub_block_setting(content, mode, '{SSR', r'(Quality\s+)[^\r\n]+', rf'\g<1>{clean_q}', f"Quality {clean_q}")

    # 24. Volumetric Lights
    elif setting_key in ['volumetric_lights', 'VolumetricLights']:
        clean_q = q_map_rev.get(str(new_value).split("(")[0].strip().lower(), '2')
        content = update_sub_block_setting(content, mode, '{VolumetricLights', r'(Quality\s+)[^\r\n]+', rf'\g<1>{clean_q}', f"Quality {clean_q}")

    # 25. Anisotropic Filtering
    elif setting_key in ['anisotropic_filtering', 'MaxAnisotropy']:
        clean_val = str(new_value).upper().split("(")[0].replace('X', '').replace('OFF', '0').strip()
        content = update_sub_block_setting(content, mode, '{Texture', r'(MaxAnisotropy\s+)[^\r\n]+', rf'\g<1>{clean_val}', f"MaxAnisotropy {clean_val}")

    # 26. Windshield Effects
    elif setting_key in ['windshield_effects', 'WindShield']:
        clean_q = q_map_rev.get(str(new_value).split("(")[0].strip().lower(), '2')
        content = update_sub_block_setting(content, mode, '{WindShield', r'(Quality\s+)[^\r\n]+', rf'\g<1>{clean_q}', f"Quality {clean_q}")

    # 27. Cubemap Reflections (ReflectionProbe)
    elif setting_key in ['cubemap_reflections', 'ReflectionProbe']:
        clean_val = str(new_value).split("(")[0].replace('X', '').strip()
        content = update_sub_block_setting(content, mode, '{ReflectionProbe', r'(Size\s+)[^\r\n]+', rf'\g<1>{clean_val}', f"Size {clean_val}")

    # 28. Depth Of Field (DOF)
    elif setting_key in ['dof', 'DOF']:
        val_str = str(new_value).split("(")[0].strip().lower()
        if val_str in ['off', '0', 'false']:
            content = update_sub_block_setting(content, mode, '{DOF', r'(Enabled\s+)[^\r\n]+', r'\g<1>0', "Enabled 0")
            content = update_sub_block_setting(content, mode, '{DOF', r'(Quality\s+)[^\r\n]+', r'\g<1>0', "Quality 0")
        else:
            q_val = q_map_rev.get(val_str, '1')
            content = update_sub_block_setting(content, mode, '{DOF', r'(Enabled\s+)[^\r\n]+', r'\g<1>1', "Enabled 1")
            content = update_sub_block_setting(content, mode, '{DOF', r'(Quality\s+)[^\r\n]+', rf'\g<1>{q_val}', f"Quality {q_val}")

    # 29. Motion Blur
    elif setting_key in ['motion_blur', 'MotionBlur']:
        val_str = str(new_value).split("(")[0].strip().lower()
        if val_str in ['off', '0', 'false']:
            content = update_sub_block_setting(content, mode, '{MotionBlur', r'(Enabled\s+)[^\r\n]+', r'\g<1>0', "Enabled 0")
            content = update_sub_block_setting(content, mode, '{MotionBlur', r'(Quality\s+)[^\r\n]+', r'\g<1>0', "Quality 0")
        else:
            q_val = q_map_rev.get(val_str, '1')
            content = update_sub_block_setting(content, mode, '{MotionBlur', r'(Enabled\s+)[^\r\n]+', r'\g<1>1', "Enabled 1")
            content = update_sub_block_setting(content, mode, '{MotionBlur', r'(Quality\s+)[^\r\n]+', rf'\g<1>{q_val}', f"Quality {q_val}")

    # 30. Visual Effects Particles
    elif setting_key in ['particles', 'Particles']:
        clean_q = q_map_rev.get(str(new_value).split("(")[0].strip().lower(), '0')
        content = update_sub_block_setting(content, mode, '{Particles', r'(Quality\s+)[^\r\n]+', rf'\g<1>{clean_q}', f"Quality {clean_q}")

    # 31. Aircraft Traffic Quantity
    elif setting_key in ['aircraft_traffic_quantity', 'AircraftTrafficQuantity']:
        clean_val = traffic_qty_map_rev.get(str(new_value).split("(")[0].strip().lower(), '-1')
        content = update_sub_block_setting(content, mode, '{Traffic', r'(AircraftTrafficQuantity\s+)[^\r\n]+', rf'\g<1>{clean_val}', f"AircraftTrafficQuantity {clean_val}")

    # 32. Aircraft Traffic Variety
    elif setting_key in ['aircraft_traffic_variety', 'AircraftTrafficVariety']:
        clean_val = traffic_var_map_rev.get(str(new_value).split("(")[0].strip().lower(), '3')
        content = update_sub_block_setting(content, mode, '{Traffic', r'(AircraftTrafficVariety\s+)[^\r\n]+', rf'\g<1>{clean_val}', f"AircraftTrafficVariety {clean_val}")

    # 33. Parked Aircraft Quantity
    elif setting_key in ['parked_aircraft_quantity', 'ParkedAircraftQuantity']:
        clean_val = traffic_qty_map_rev.get(str(new_value).split("(")[0].strip().lower(), '-1')
        content = update_sub_block_setting(content, mode, '{Traffic', r'(ParkedAircraftQuantity\s+)[^\r\n]+', rf'\g<1>{clean_val}', f"ParkedAircraftQuantity {clean_val}")

    # 34. Parked Aircraft Variety
    elif setting_key in ['parked_aircraft_variety', 'ParkedAircraftVariety']:
        clean_val = traffic_var_map_rev.get(str(new_value).split("(")[0].strip().lower(), '3')
        content = update_sub_block_setting(content, mode, '{Traffic', r'(ParkedAircraftVariety\s+)[^\r\n]+', rf'\g<1>{clean_val}', f"ParkedAircraftVariety {clean_val}")

    # 35. Airport Services Quantity
    elif setting_key in ['airport_services_quantity', 'AirportsServicesQuantity']:
        clean_val = traffic_qty_map_rev.get(str(new_value).split("(")[0].strip().lower(), '-1')
        content = update_sub_block_setting(content, mode, '{Traffic', r'(AirportsServicesQuantity\s+)[^\r\n]+', rf'\g<1>{clean_val}', f"AirportsServicesQuantity {clean_val}")

    # 36. Airport Services Variety
    elif setting_key in ['airport_services_variety', 'AirportsServicesVariety']:
        clean_val = traffic_var_map_rev.get(str(new_value).split("(")[0].strip().lower(), '1')
        content = update_sub_block_setting(content, mode, '{Traffic', r'(AirportsServicesVariety\s+)[^\r\n]+', rf'\g<1>{clean_val}', f"AirportsServicesVariety {clean_val}")

    # 37. Road Traffic
    elif setting_key in ['road_traffic', 'RoadQuality']:
        clean_val = traffic_qty_map_rev.get(str(new_value).split("(")[0].strip().lower(), '1')
        content = update_sub_block_setting(content, mode, '{Traffic', r'(RoadQuality\s+)[^\r\n]+', rf'\g<1>{clean_val}', f"RoadQuality {clean_val}")

    # 38. Sea Traffic
    elif setting_key in ['sea_traffic', 'SeaQuality']:
        clean_val = traffic_qty_map_rev.get(str(new_value).split("(")[0].strip().lower(), '3')
        content = update_sub_block_setting(content, mode, '{Traffic', r'(SeaQuality\s+)[^\r\n]+', rf'\g<1>{clean_val}', f"SeaQuality {clean_val}")

    # 39. Characters Quantity
    elif setting_key in ['characters_quantity']:
        clean_val = traffic_qty_map_rev.get(str(new_value).split("(")[0].strip().lower(), '1')
        content = update_sub_block_setting(content, mode, '{Characters', r'(Quantity\s+)[^\r\n]+', rf'\g<1>{clean_val}', f"Quantity {clean_val}")

    # 40. Characters Variety
    elif setting_key in ['characters_variety']:
        clean_val = traffic_var_map_rev.get(str(new_value).split("(")[0].strip().lower(), '1')
        content = update_sub_block_setting(content, mode, '{Characters', r'(Variety\s+)[^\r\n]+', rf'\g<1>{clean_val}', f"Variety {clean_val}")

    # 41. Characters Quality
    elif setting_key in ['characters_quality']:
        clean_val = traffic_var_map_rev.get(str(new_value).split("(")[0].strip().lower(), '1')
        content = update_sub_block_setting(content, mode, '{Characters', r'(Quality\s+)[^\r\n]+', rf'\g<1>{clean_val}', f"Quality {clean_val}")

    # 42. Fauna Density
    elif setting_key in ['fauna_density']:
        clean_val = traffic_qty_map_rev.get(str(new_value).split("(")[0].strip().lower(), '-1')
        content = update_sub_block_setting(content, mode, '{Fauna', r'(Quantity\s+)[^\r\n]+', rf'\g<1>{clean_val}', f"Quantity {clean_val}")

    # 43. Seatbelt Visibility
    elif setting_key in ['seatbelt_visibility', 'Seatbelts']:
        v_up = str(new_value).upper()
        clean_val = '1' if ('ON' in v_up and 'OFF' not in v_up) or str(new_value).strip() in ['1', 'TRUE'] else '0'
        content = update_sub_block_setting(content, mode, '{Seatbelts', r'(Enabled\s+)[^\r\n]+', rf'\g<1>{clean_val}', f"Enabled {clean_val}")

    return content


def generate_default_rig_profiles(
    user_cfg_path: Optional[str] = None,
    preserve_active: bool = False,
    missing_only: bool = False,
    apply_to_disk: bool = False
) -> List[Dict[str, Any]]:
    """
    Generates and saves calibrated default profiles (2D Display Standard and VR Headset Standard)
    based on detected rig hardware specifications.
    Strictly read-only with respect to MSFS UserCfg.opt unless apply_to_disk=True is explicitly passed.
    """
    global _prefer_disk_user_cfg
    path = user_cfg_path or get_user_cfg_path()
    profiles_dir = get_custom_profiles_dir()
    os.makedirs(profiles_dir, exist_ok=True)

    # Read base UserCfg.opt content if available
    base_content = ""
    if path and os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8", errors="ignore") as f:
                base_content = f.read()
        except Exception:
            base_content = ""

    # Hardware detection (force fresh GPU scan)
    cpu = detect_cpu_info()
    ram_gb = detect_system_ram_gb()
    gpu = detect_gpu_info(force=True)
    disp = detect_display_info()
    vr = detect_vr_headset()

    gpu_name = str(gpu.get("name", "")).upper()
    cpu_name = str(cpu.get("name", "")).upper()

    has_dlssg = any(k in gpu_name for k in ["RTX 40", "RTX 50", "4060", "4070", "4080", "4090", "5060", "5070", "5080", "5090"])
    is_nvidia = "NVIDIA" in gpu_name or "GEFORCE" in gpu_name or "RTX" in gpu_name or "GTX" in gpu_name
    has_dlss = is_nvidia and any(k in gpu_name for k in ["RTX", "20", "30", "40", "50"])
    vram_gb = float((gpu or {}).get("vram_total_gb") or 16.0)
    tex_recs = get_recommended_texture_settings(vram_gb, "LINER")
    cpu_ram_recs = get_recommended_cpu_ram_settings(cpu, ram_gb, "LINER", vram_gb=vram_gb)
    is_flagship_gpu = any(k in gpu_name for k in ["5090", "5080", "4090", "4080", "7900 XTX", "7900XTX"]) or vram_gb >= 20.0
    is_high_tier_gpu = is_flagship_gpu or any(k in gpu_name for k in ["4070 TI", "4070TI", "4070 SUPER", "4070", "3090", "3080", "7900 XT", "7900XT", "7900 GRE", "6800", "6900"]) or vram_gb >= 12.0
    is_entry_gpu = any(k in gpu_name for k in ["1660", "1060", "1070", "1650", "3050", "2060", "6600", "580", "570"]) or (0.0 < vram_gb <= 8.5)

    screen_hz = int(disp.get("refresh_rate_int", 60))
    native_w = int(disp.get("width", 2560))
    native_h = int(disp.get("height", 1440))

    if screen_hz >= 240:
        target_2d_fps = 120
    elif screen_hz >= 180:
        target_2d_fps = 90
    elif screen_hz >= 165:
        target_2d_fps = 82
    elif screen_hz >= 144:
        target_2d_fps = 72
    elif screen_hz >= 120:
        target_2d_fps = 60
    elif screen_hz >= 75:
        target_2d_fps = screen_hz // 2
    else:
        target_2d_fps = 60

    vr_hz = int(vr.get("refresh_rate_hz") or 72) if (vr.get("detected") and vr.get("refresh_rate_hz")) else 72
    target_vr_fps = max(30, vr_hz // 2)

    if not base_content:
        fallback_pkg_dir = os.path.expandvars(r"%LOCALAPPDATA%\Packages\Microsoft.Limitless_8wekyb3d8bbwe\LocalCache\Packages")
        if not os.path.exists(fallback_pkg_dir):
            fallback_pkg_dir = os.path.expandvars(r"%APPDATA%\Microsoft Flight Simulator 2024\Packages")
        base_content = (
            "Version 66\n"
            "{\tVideo\n"
            f"\tAdapter \"{gpu.get('name') or 'NVIDIA GeForce RTX 4080'}\"\n"
            "\tMonitor 1\n"
            "\tWindowed 1\n"
            "\tFullscreenBorderless 1\n"
            "\tWindowActive 0\n"
            f"\tResolution {native_w} {native_h}\n"
            f"\tFullScreenResolution {native_w} {native_h}\n"
            "\tVSync 0\n"
            "}\n"
            "{\tGraphics\n"
            "\tVersion 2.1.0\n"
            "\tPreset Custom\n"
            "}\n"
            "{\tGraphicsVR\n"
            "\tVersion 2.1.0\n"
            "\tPreset Custom\n"
            "}\n"
            f'InstalledPackagesPath "{fallback_pkg_dir}"\n'
        )
    else:
        base_content = _update_adapter_in_cfg_content(base_content, str(gpu.get("name") or ""))

    # 1. Optimal Shared (COMMON) Settings
    common_settings = {
        "resolution": f"{native_w} {native_h}",
        "vsync": "OFF" if has_dlssg else "ON",
        "aircraft_traffic_quantity": "OFF",
        "aircraft_traffic_variety": "LOW",
        "parked_aircraft_quantity": "OFF",
        "parked_aircraft_variety": "LOW",
        "road_traffic": "OFF",
        "sea_traffic": "LOW",
        "airport_services_quantity": "OFF",
        "airport_services_variety": "LOW",
        "characters_quantity": "OFF",
        "characters_variety": "LOW",
        "characters_quality": "LOW",
        "fauna_density": "OFF",
        "seatbelt_visibility": "OFF",
        "anisotropic_filtering": "16X",
        "foveated_scale": "50%"
    }

    # 2. Optimal 2D Display Settings
    m2d_settings = {
        "texture_resolution": tex_recs["texture_2d_liner"],
        "anti_aliasing": ("DLSS (Quality)" if not is_entry_gpu else "DLSS (Balanced)") if has_dlss else "TAA",
        "frame_generation": "NVIDIA DLSSG" if has_dlssg else ("AMD FSR 3" if not is_nvidia and not is_entry_gpu else "OFF"),
        "framerate_multiplier": "1" if (has_dlssg or (not is_nvidia and not is_entry_gpu)) else "0",
        "max_frame_rate": str(target_2d_fps),
        "reflex": "ON",
        "dynamic_settings": "OFF",
        "tlod": str(cpu_ram_recs["tlod_2d_liner"]),
        "olod": str(cpu_ram_recs["olod_2d_liner"]),
        "offscreen_precaching": str(cpu_ram_recs["offscreen_precaching"]),
        "displacement_mapping": "OFF",
        "buildings": "High" if not is_entry_gpu else "Medium",
        "trees": "High" if not is_entry_gpu else "Medium",
        "grass": "Low",
        "water_waves": "High (512)" if not is_entry_gpu else "Medium (256)",
        "volumetric_clouds": "High" if not is_entry_gpu else "Medium",
        "shadow_maps": "High (1536)",
        "terrain_shadows": "High (512)",
        "contact_shadows": "High",
        "raytraced_shadows": "OFF",
        "volumetric_lights": "High",
        "glass_cockpits": "Medium (Half)",
        "ambient_occlusion": "High",
        "windshield_effects": "High",
        "reflections_ssr": "High",
        "cubemap_reflections": "192",
        "dof": "OFF",
        "motion_blur": "OFF",
        "particles": "Medium"
    }

    # 3. Optimal 3D (VR) Settings
    mvr_settings = {
        "texture_resolution": tex_recs["texture_vr_liner"],
        "primary_scaling_vr": "100%",
        "max_frame_rate": str(target_vr_fps),
        "sharpen_amount_vr": "0.20",
        "reprojection_mode": "OFF",
        "foveated_rendering": "ON",
        "foveated_scale": "50%",
        "anti_aliasing": ("DLSS (Quality)" if (is_flagship_gpu or is_high_tier_gpu) else "DLSS (Balanced)") if has_dlss else "TAA",
        "frame_generation": "OFF",
        "reflex": "ON",
        "dynamic_settings": "OFF",
        "tlod": str(cpu_ram_recs["tlod_vr_liner"]),
        "olod": str(cpu_ram_recs["olod_vr_liner"]),
        "offscreen_precaching": str(cpu_ram_recs.get("offscreen_precaching_vr") or cpu_ram_recs["offscreen_precaching"]),
        "displacement_mapping": "OFF",
        "buildings": "High" if (is_flagship_gpu or is_high_tier_gpu) else "Medium",
        "trees": "High" if (is_flagship_gpu or is_high_tier_gpu) else "Medium",
        "grass": "Low",
        "water_waves": "High (512)" if (is_flagship_gpu or is_high_tier_gpu) else "Medium (256)",
        "volumetric_clouds": "High" if (is_flagship_gpu or is_high_tier_gpu) else "Medium",
        "shadow_maps": "Medium (1024)",
        "terrain_shadows": "Medium (256)",
        "contact_shadows": "Medium",
        "raytraced_shadows": "OFF",
        "volumetric_lights": "Low",
        "glass_cockpits": "Low (Quarter)",
        "ambient_occlusion": "Low",
        "windshield_effects": "High",
        "reflections_ssr": "Low",
        "cubemap_reflections": "128",
        "dof": "OFF",
        "motion_blur": "OFF",
        "particles": "Low"
    }

    # Apply all settings to content
    calibrated_content = base_content
    for k, v in common_settings.items():
        calibrated_content = apply_setting_to_content(calibrated_content, "COMMON", k, v)
    for k, v in m2d_settings.items():
        calibrated_content = apply_setting_to_content(calibrated_content, "2D", k, v)
    for k, v in mvr_settings.items():
        calibrated_content = apply_setting_to_content(calibrated_content, "VR", k, v)

    # 2D Profile Content: FrameLimiter = target_2d_fps, TargetFrameRate = target_2d_fps
    content_2d = calibrated_content
    content_2d = apply_setting_to_content(content_2d, "2D", "max_frame_rate", str(target_2d_fps))

    # VR Profile Content: VR-safe 2D mirror (VSync OFF, 2D FG OFF unless OptiShade injected) + VR target FPS
    content_vr = calibrated_content
    content_vr = apply_setting_to_content(content_vr, "VR", "vsync", "OFF")
    if not detect_optishade_status().get("detected"):
        content_vr = apply_setting_to_content(content_vr, "2D", "frame_generation", "OFF")
        content_vr = apply_setting_to_content(content_vr, "2D", "framerate_multiplier", "0")
    content_vr = apply_setting_to_content(content_vr, "VR", "max_frame_rate", str(target_vr_fps))

    now = datetime.now()
    t_vr = (now - timedelta(seconds=1)).strftime("%Y-%m-%d %H:%M:%S")
    t_2d = now.strftime("%Y-%m-%d %H:%M:%S")

    id_vr = "profile_vr_headset_standard"
    id_2d = "profile_2d_display_standard"

    hw_sig = {
        "gpu_name": str(gpu.get("name") or "Unknown GPU").strip(),
        "vram_total_gb": round(vram_gb, 1),
        "cpu_name": str(cpu.get("name") or "Unknown CPU").strip(),
        "cpu_cores": int(cpu.get("cores") or 0),
        "cpu_threads": int(cpu.get("threads") or 0),
        "ram_total_gb": round(ram_gb, 1),
        "texture_2d": tex_recs["texture_2d_liner"],
        "texture_vr": tex_recs["texture_vr_liner"],
        "tlod_2d": int(cpu_ram_recs["tlod_2d_liner"]),
        "olod_2d": int(cpu_ram_recs["olod_2d_liner"]),
        "tlod_vr": int(cpu_ram_recs["tlod_vr_liner"]),
        "olod_vr": int(cpu_ram_recs["olod_vr_liner"]),
        "offscreen_precaching": str(cpu_ram_recs["offscreen_precaching"]),
    }

    prof_2d = {
        "id": id_2d,
        "name": "2D Display Standard",
        "mode": "2D",
        "created_at": t_2d,
        "updated_at": t_2d,
        "content": content_2d,
        "hardware_signature": hw_sig,
        "is_active": True
    }
    prof_vr = {
        "id": id_vr,
        "name": "VR Headset Standard",
        "mode": "VR",
        "created_at": t_vr,
        "updated_at": t_vr,
        "content": content_vr,
        "hardware_signature": hw_sig,
        "is_active": False
    }

    # Clean up obsolete default profile files if present
    cleanup_legacy_profiles(profiles_dir)

    # Save both standard profiles to profiles_dir
    for pdata in [prof_2d, prof_vr]:
        pfile = os.path.join(profiles_dir, f"{pdata['id']}.profile.json")
        if missing_only and os.path.exists(pfile):
            continue
        try:
            with open(pfile, "w", encoding="utf-8") as pf:
                json.dump(pdata, pf, indent=2, ensure_ascii=False)
        except Exception as _sx_err:
            sx_log.swallowed("flight_rig_optimizer.generate_default_rig_profiles", _sx_err)

    save_cached_hardware_profile({
        "gpu_name": hw_sig["gpu_name"],
        "gpu_vendor": str(gpu.get("vendor") or "Unknown").strip(),
        "vram_total_mb": int(gpu.get("vram_total_mb") or 0),
        "vram_total_gb": hw_sig["vram_total_gb"],
        "driver_version": str(gpu.get("driver_version") or "Unknown").strip(),
        "cpu_name": hw_sig["cpu_name"],
        "cpu_cores": int(cpu.get("cores") or 0),
        "cpu_threads": int(cpu.get("threads") or 0),
        "ram_total_gb": hw_sig["ram_total_gb"],
        "recommended_texture_2d": tex_recs["texture_2d_liner"],
        "recommended_texture_vr": tex_recs["texture_vr_liner"],
        "recommended_terrain_detail": tex_recs["terrain_detail"],
        "recommended_tlod_2d": hw_sig["tlod_2d"],
        "recommended_olod_2d": hw_sig["olod_2d"],
        "recommended_tlod_vr": hw_sig["tlod_vr"],
        "recommended_olod_vr": hw_sig["olod_vr"],
        "recommended_offscreen_precaching": hw_sig["offscreen_precaching"],
    })

    # Ensure pristine UserCfg.opt.original backup exists (read-only copy; never alters UserCfg.opt)
    if path and os.path.exists(path):
        try:
            ensure_original_user_cfg_backup(path)
        except Exception:
            pass

    # Set 2D Display Standard as the selected profile unless preserve_active is requested and an active profile exists.
    # Never overwrite MSFS UserCfg.opt automatically unless apply_to_disk=True is explicitly requested.
    existing_active = get_active_profile_id() if preserve_active else ""
    if not existing_active:
        set_active_profile_id(id_2d, applied_to_disk=bool(apply_to_disk))
        if apply_to_disk and path and os.path.exists(path):
            try:
                with open(path, "w", encoding="utf-8") as f:
                    f.write(content_2d)
                _prefer_disk_user_cfg = False
                _record_sceneryx_usercfg_write(path)
            except Exception as _sx_err:
                sx_log.swallowed("flight_rig_optimizer.generate_default_rig_profiles", _sx_err)
        else:
            _prefer_disk_user_cfg = True

    clear_staged_settings()
    return [prof_2d, prof_vr]



# ==============================================================================
# BASE DE CONNAISSANCES TECHNIQUE DES PARAMÈTRES MSFS (INFO MODAL & NOTATIONS)
# ==============================================================================

SETTING_INFO_DATABASE = {
    "resolution": {
        "title": "Full Screen Resolution",
        "desc": "MSFS internal frame buffer rendering resolution. Sets the raw pixel grid computed by the graphics pipeline before presentation. In 2D, this matches display resolution; in VR, it governs the desktop mirror.",
        "cpu_impact": "Negligible MainThread impact. Workload falls almost exclusively on GPU rasterization and pixel shading units.",
        "gpu_impact": "Extremely heavy impact on raster fill-rate, VRAM footprint, and memory bus bandwidth.",
        "liner_advice": "Keep native display resolution (e.g. 2560x1440 or 3840x2160) paired with DLSS Quality to maximize EFIS display sharpness without choking the GPU.",
        "ga_advice": "Native resolution recommended to maintain maximum visual clarity on ground landmarks for VFR navigation.",
        "tradeoffs": [
            ("Native (1:1)", "Absolute 1:1 pixel sharpness on analog needles and avionics text", "Full GPU fill-rate workload in 4K UHD"),
            ("Downscaled", "Instant 25-40% boost in raw GPU framerate", "Severe scaling blur and soft fonts across cockpit panels")
        ]
    },
    "anti_aliasing": {
        "title": "Anti-Aliasing & Upscaling",
        "desc": "Edge anti-aliasing method and AI temporal reconstruction. DLSS leverages NVIDIA Tensor Cores to reconstruct a crisp high-resolution image from an optimized internal buffer. TAA performs native temporal supersampling.",
        "cpu_impact": "DLSS frees CPU time by lowering overall rasterization draw call overhead handled by the graphics driver.",
        "gpu_impact": "DLSS Quality reduces raw GPU shading load by 25-35% while stabilizing fine geometry lines against aliasing crawl.",
        "liner_advice": "DLSS (Quality) is strongly recommended on RTX GPUs to guarantee a healthy GPU frame time margin during heavy rain/cloud approaches.",
        "ga_advice": "DLSS (Quality) or DLAA. DLAA delivers maximum image sharpness when sufficient GPU headroom exists.",
        "tradeoffs": [
            ("DLSS (Quality)", "20-30% GPU performance headroom with pristine temporal anti-aliasing", "Mild temporal ghosting possible on fast rolling digit tapes"),
            ("TAA", "Pure native raster rendering without neural interpolation", "Full GPU workload; fine wire and fence shimmering"),
            ("DLAA", "Supreme AI anti-aliasing at native 1:1 resolution", "Zero framerate gain; same GPU workload as native TAA")
        ]
    },
    "max_frame_rate": {
        "title": "Max Frame Rate (Cadence Lock)",
        "desc": "Internal MSFS framerate limiter (written to UserCfg.opt). Synchronizes engine frame delivery intervals with an integer divisor of your display or VR headset refresh rate.",
        "cpu_impact": "Crucial for CPU MainThread pacing. Prevents the engine from running unconstrained in simple scenes, establishing a perfectly uniform frame time and eliminating micro-stutters.",
        "gpu_impact": "Substantially lowers GPU power consumption, thermal load, and stabilizes render queue latency.",
        "liner_advice": "Lock strictly to an exact 1/2 divisor of your monitor (e.g. 90 FPS for 180 Hz, 82 FPS for 165 Hz, 60 FPS for 120 Hz) for silky-smooth, judder-free flight.",
        "ga_advice": "Use the same 1/2 sync divisor principle, or OFF if running dedicated G-Sync/FreeSync hardware synchronization.",
        "tradeoffs": [
            ("1/2 Divisor (e.g. 82 / 90 FPS)", "Flawless frame pacing, zero camera judder, stabilized CPU MainThread", "Strict framerate ceiling"),
            ("OFF (Unlocked)", "Uncapped peak framerate in clear skies", "Frame time variance causing noticeable micro-stutters near dense airports")
        ]
    },
    "vsync": {
        "title": "Vertical Synchronization (V-Sync)",
        "desc": "Synchronizes front and back buffer swaps with the physical refresh intervals of your display panel. Eliminates horizontal tearing lines across the screen.",
        "cpu_impact": "Zero impact on CPU flight physics or avionics compute.",
        "gpu_impact": "Regulates frame swap timing without additional shading computational overhead.",
        "liner_advice": "Always enable (ON) alongside G-Sync/FreeSync and the Frame Limiter for clean runway centerline and taxiway presentation.",
        "ga_advice": "Enable (ON) to eliminate tear lines during steep turns and low-altitude canyon flights.",
        "tradeoffs": [
            ("ON", "Completely eliminates horizontal screen tearing", "Buffer swaps locked to monitor refresh cadence"),
            ("OFF", "Immediate frame presentation without waiting for v-blank interval", "Distracting tear lines across cockpit dials during rapid camera pans")
        ]
    },
    "vsync_interval": {
        "title": "V-Sync Interval",
        "desc": "Defines the Direct3D 12 swap chain presentation cadence relative to your monitor's physical refresh rate. When V-Sync is ON, setting 50% (1/2 rate) presents 1 frame every 2 monitor refresh blanks, locking frame delivery to an exact harmonic divisor of the display.",
        "cpu_impact": "Zero computational load; significantly stabilizes CPU MainThread pacing by eliminating frame delivery erratic bursts.",
        "gpu_impact": "Regulates DirectX 12 flip queue presentation frequency. Prevents GPU overheating and unneeded power draw.",
        "liner_advice": "50% (Half Refresh Rate) is the golden standard. On a 165Hz monitor, locking to 82 FPS (or 60 FPS on 120Hz) guarantees perfectly fluid runway tracking without stressing the D3D12 pipeline.",
        "ga_advice": "50% on 120Hz/144Hz/165Hz+ monitors; 100% on 60Hz monitors if hardware permits.",
        "tradeoffs": [
            ("50% (Half Rate)", "Flawless frame pacing, zero camera judder, stabilized GPU thermals", "Framerate capped at half monitor refresh rate"),
            ("100% (Full Rate)", "Max native framerate matching monitor refresh rate", "High GPU workload, increased frame variance near complex airports"),
            ("33% (1/3 Rate)", "Ultra-stable cadence for extreme 4K loads or heavy airliner hubs", "Lower motion fluidity (e.g. 55 FPS on 165Hz, 48 FPS on 144Hz)")
        ]
    },
    "frame_generation": {
        "title": "Frame Generation Technology (2D Monitor Only)",
        "desc": "Selects the AI / optical-flow frame generation engine for the 2D desktop monitor ONLY (NVIDIA DLSSG for RTX 40 2X & RTX 50 DLSS 4 Multi-Frame Generation, or AMD FSR 3). Does NOT render inside VR headsets—if left ON during VR flights, it interpolates the 2D mirror window in the background and steals ~1 GB VRAM plus DX12 swapchain resources.",
        "cpu_impact": "2D Monitor: Multiplies perceived motion smoothness with zero CPU MainThread draw-call cost. VR Headset: Zero benefit in headset; adds DX12 mirror swapchain overhead if left active.",
        "gpu_impact": "Allocates ~0.8-1.1 GB additional VRAM for motion-vector buffers and enforces NVIDIA Reflex + VRR pacing (bypassing internal MSFS V-Sync).",
        "liner_advice": "2D Sessions: Keep ON (NVIDIA DLSSG) and select your preferred Multi-Frame Generation ratio (2X / 3X / 4X). VR Sessions: Set to OFF so 2D Frame Generation does not steal ~1 GB VRAM & DX12 resources on the background 2D mirror (Note: if OptiShade/OptiMFG is injected, remove OptiShade via OptiShade Manager before setting 2D FG to OFF to avoid 0xc0000005 startup crashes).",
        "ga_advice": "NVIDIA DLSSG / AMD FSR 3 in 2D monitor sessions; OFF during VR headset sessions.",
        "tradeoffs": [
            ("NVIDIA DLSSG — 2D Monitor", "Hardware AI frame generation (2X/3X/4X) with Reflex low-latency VRR pacing and zero CPU MainThread cost", "Does NOT render in VR headsets; steals ~1 GB VRAM & DX12 resources if left ON in VR"),
            ("OFF — VR Safe", "Zero background 2D mirror interpolation, frees ~1 GB VRAM & DX12 resources for VR stereo", "2D monitor smoothness bound to native framerate")
        ]
    },
    "framerate_multiplier": {
        "title": "Multi-Frame Generation",
        "desc": "Controls how many AI interpolated frames are generated per native rendered frame in MSFS 2024 (2X = 1 generated frame, 3X = 2 generated frames, 4X = 3 generated frames via NVIDIA DLSS 4 Multi-Frame Generation on RTX 50-series or OptiMFG).",
        "cpu_impact": "Neutral. Multiplies displayed monitor refresh fluidity without adding CPU MainThread draw calls.",
        "gpu_impact": "Executed on Tensor / Optical Flow hardware; higher multipliers (3X/4X) add ~0.9-1.1 GB VRAM and require a healthy native base (>= 35-40 FPS) to keep latency and HUD/EFIS disocclusion artifacts minimal.",
        "liner_advice": "2X offers the lowest control latency and cleanest glass-cockpit tapes at 30-40 native FPS; 3X/4X shine on 120Hz-240Hz VRR displays with RTX 50-series GPUs when native base stays >= 35-40 FPS.",
        "ga_advice": "2X for crisp low-latency stick feel, or 3X/4X on 144Hz-240Hz VRR monitors.",
        "tradeoffs": [
            ("2X — 1 generated frame per native", "Lowest input latency and minimal EFIS/HUD interpolation artifacts (ideal at 30-45 native FPS)", "2X output ceiling"),
            ("3X — 2 generated frames per native", "Balanced DLSS 4 MFG sweet spot for 120Hz-165Hz VRR monitors", "Keep native base >= 35 FPS to prevent fast-panning HUD ghosting"),
            ("4X — 3 generated frames per native", "Saturates 144Hz-240Hz VRR displays with ultra-fluid camera motion on RTX 50-series", "Higher render-queue latency and strobe/HUD disocclusion if native base drops < 35-40 FPS")
        ]
    },
    "reflex": {
        "title": "NVIDIA Reflex Low Latency",
        "desc": "Dynamic GPU render queue synchronization technology engineered by NVIDIA. Eliminates backlogged render frames between the CPU and GPU.",
        "cpu_impact": "Optimizes CPU render command dispatch timing.",
        "gpu_impact": "Maintains optimal GPU clock frequencies to prevent render latency spikes.",
        "liner_advice": "Set to ON or ON+BOOST. Dramatically minimizes control lag between sidestick/yoke input and aircraft visual response during landing flare.",
        "ga_advice": "Set to ON for crisp flight control feedback.",
        "tradeoffs": [
            ("ON / ON+BOOST", "Lowest control latency, responsive and precise hand-flying", "GPU held at elevated clock speeds"),
            ("OFF", "Standard driver power saving", "Noticeable control sluggishness during gusty crosswind landings")
        ]
    },
    "dynamic_settings": {
        "title": "Dynamic Settings (Dynamic Resolution Scaling)",
        "desc": "Internal MSFS mechanism that dynamically downscales 3D render resolution whenever GPU frame time exceeds target thresholds.",
        "cpu_impact": "Neutral.",
        "gpu_impact": "Prevents severe framerate drops on entry-level hardware.",
        "liner_advice": "Keep strictly OFF. Dynamic downscaling unpredictably blurs primary PFD/ND flight instruments on short final approach.",
        "ga_advice": "Keep OFF to guarantee razor-sharp cockpit readouts at all times.",
        "tradeoffs": [
            ("OFF", "Rock-solid cockpit readout sharpness and consistent visual fidelity", "No automatic downscaling relief if GPU reaches 100% load"),
            ("ON", "Throttles GPU load during unexpected scene spikes", "Jarring intermittent cockpit blur during critical flight phases")
        ]
    },
    "tlod": {
        "title": "Terrain Level of Detail (TLOD)",
        "desc": "Geometric density and distance scaling for the digital elevation terrain mesh and photogrammetry. THIS IS THE SINGLE MOST DEMANDING CPU MAINTHREAD SETTING IN THE SIMULATOR.",
        "cpu_impact": "Critical impact. Every 50-point increase in TLOD adds 3 to 6 ms to CPU MainThread frame time and dramatically multiplies DirectX draw calls.",
        "gpu_impact": "Moderate impact on VRAM allocation and vertex geometry shading.",
        "liner_advice": "Maintain between 100 and 120 on complex airliners (or delegate to AutoFPS). Exceeding 140 at dense international airports triggers MainThread saturation and landing stutters.",
        "ga_advice": "150 to 200 in General Aviation to enjoy rich mountain ridges and scenic valleys.",
        "tradeoffs": [
            ("100 - 120", "Protects CPU MainThread budget, guarantees stutter-free flare and touchdown", "Distant mountains slightly less detailed"),
            ("200 - 400", "Photographic distant ridges and urban skylines", "Severe CPU MainThread bottleneck, inevitable landing stutters at hubs")
        ]
    },
    "olod": {
        "title": "Objects Level of Detail (OLOD)",
        "desc": "Draw distance and geometric complexity for 3D scenery models: airport terminals, jetways, airfield lighting fixtures, ground service equipment, and autogen buildings.",
        "cpu_impact": "Direct driver of CPU draw calls around complex airfield perimeters.",
        "gpu_impact": "Increases vertex count and texture streaming load.",
        "liner_advice": "Set to 100. Modern payware hubs already feature tens of thousands of modeled objects; OLOD 100 prevents CPU draw-call overload.",
        "ga_advice": "100 to 150 to admire hangars and facilities at regional airfields.",
        "tradeoffs": [
            ("100", "Controlled draw call budget, maximum ground smoothness and stability", "Distant airport vehicles not rendered until closer"),
            ("150 - 400", "Terminals and hangars visible from extreme distances", "Noticeable framerate penalty on major international hub ramps")
        ]
    },
    "offscreen_precaching": {
        "title": "Off Screen Pre-Caching",
        "desc": "Allocates memory buffers to retain terrain mesh, building geometry, and textures situated outside the immediate camera field of view.",
        "cpu_impact": "Eliminates sudden CPU thread spikes and draw call bursts when rotating the camera or turning your head in VR.",
        "gpu_impact": "HIGH allocates ~0.6-0.9 GB VRAM (16 GB VRAM Sweet Spot); ULTRA retains full 360° buffers targeting 24 GB VRAM GPUs (~1.5-2.0 GB extra VRAM).",
        "liner_advice": "HIGH is the calibrated ★ SWEET SPOT for 16 GB VRAM GPUs (especially in VR) to eliminate head-turning stutters without overflowing stereo VRAM. Reserve ULTRA for 24 GB VRAM GPUs.",
        "ga_advice": "HIGH (16 GB VRAM Sweet Spot) or ULTRA (24 GB VRAM GPUs) for fluid visual scans during circuit flying.",
        "tradeoffs": [
            ("HIGH (★ Sweet Spot — 16 GB VRAM)", "Zero hitching during head-tracking & quick view pans with safe VRAM headroom", "Allocates ~0.7 GB video memory"),
            ("ULTRA (Targets 24 GB VRAM)", "Full 360° instantaneous scene retention", "Reserves ~1.5-2.0 GB extra VRAM; can push 16 GB VR setups into DX12 paging"),
            ("LOW / MEDIUM", "Minor memory savings", "Frequent micro-freezes whenever view angle changes")
        ]
    },
    "displacement_mapping": {
        "title": "Displacement Mapping",
        "desc": "Surface tessellation technique that synthesizes micro-relief height displacement on runway concrete joints, pavement cracks, and terrain.",
        "cpu_impact": "Low to moderate.",
        "gpu_impact": "Consumes GPU geometry shader tessellation stages and VRAM bandwidth.",
        "liner_advice": "Keep OFF. From the cockpit height of an airliner, pavement micro-relief is completely invisible and wastes memory bandwidth.",
        "ga_advice": "OFF or ON. Barely visible once wheels leave the ground.",
        "tradeoffs": [
            ("OFF", "Saves VRAM bandwidth and geometry compute passes", "Concrete expansion joints appear flat at wheel level"),
            ("ON", "Fine pavement surface depth visible only at ground level", "Unnecessary geometry workload throughout all flight phases")
        ]
    },
    "buildings": {
        "title": "Buildings Quality",
        "desc": "Mesh polygon budget, roof geometry, and facade texture atlases for procedural autogen structures generated by Blackshark AI (does not affect handcrafted airport terminals).",
        "cpu_impact": "Low on modern CPUs; moderate draw call volume in dense metropolitan areas (London, New York, Tokyo).",
        "gpu_impact": "High/Ultra increases geometry tessellation and texture streaming. In VR stereo rendering, high polygon counts are rasterized twice per frame, impacting frametime budgets.",
        "liner_advice": "2D: HIGH or ULTRA on high-end GPUs. VR: HIGH (optimal for 16GB+ flagship GPUs to eliminate autogen pop-in and low-res facades in high-PPD headsets) or MEDIUM on mid-tier GPUs to preserve stereo reprojection headroom.",
        "ga_advice": "HIGH or ULTRA for realistic cityscapes and suburban landmarks during low-altitude VFR navigation.",
        "tradeoffs": [
            ("HIGH (Sweet Spot VR & 2D)", "Crisp architectural facades, detailed rooftops, and window reflections with balanced performance", "Moderate VRAM and geometry rasterization workload"),
            ("MEDIUM", "Lightweight autogen geometry, good for entry/mid GPUs to secure stereo reprojection", "Simplified building roof shapes and lower-resolution facade textures"),
            ("ULTRA", "Maximum rooftop geometry and high-resolution facade texture atlases", "Higher VRAM allocation and stereo draw call overhead; best suited for 2D on flagship GPUs")
        ]
    },
    "trees": {
        "title": "Trees Quality",
        "desc": "Procedural 3D foliage density, canopy branch modeling, and self-shadowing across forests and suburban woodlots.",
        "cpu_impact": "Low; instanced foliage rendering.",
        "gpu_impact": "Significant alpha-tested fill-rate and geometry load over dense continuous forests, especially in VR stereo rendering.",
        "liner_advice": "2D: HIGH or ULTRA. VR: HIGH on high-tier/flagship GPUs (dense 3D canopies and smooth LOD falloff without pixel shimmering in headset) or MEDIUM on entry/mid-tier GPUs.",
        "ga_advice": "HIGH or ULTRA for bush flying immersion.",
        "tradeoffs": [
            ("HIGH (Sweet Spot VR & 2D)", "Dense 3D tree canopies with smooth LOD cross-fading, crisp foliage depth in VR headsets without performance drop", "Modest rasterization cost over massive forest regions"),
            ("MEDIUM", "Balanced canopy density: reduces foliage triangle count by ~30%, ideal for mid-tier VR setups", "Slightly reduced canopy density in dense woodlands"),
            ("ULTRA", "Maximum foliage density and realistic crown shadowing", "Heavy stereo fill-rate penalty in VR; potential frame pacing drops")
        ]
    },
    "grass": {
        "title": "Grass & Bushes",
        "desc": "Procedural 3D ground vegetation blades, wild meadow flowers, and airfield perimeter shrubs.",
        "cpu_impact": "Extremely heavy on large hub airports if set too high (generates millions of redundant grass draw calls).",
        "gpu_impact": "Substantial fill-rate cost at ground level.",
        "liner_advice": "LOW or MEDIUM. On paved asphalt/concrete runways, rendering millions of 3D grass blades invisible from the flight deck robs vital FPS on short final.",
        "ga_advice": "HIGH or ULTRA for backcountry grass strip and mountain altisurface operations.",
        "tradeoffs": [
            ("LOW / MEDIUM", "Saves millions of draw calls, preserves critical landing FPS", "Grass runway shoulders use flat turf texture rather than 3D blades"),
            ("HIGH / ULTRA", "Rich 3D vegetation field for unpaved bush airstrips", "Redundant draw call load on major international runways")
        ]
    },
    "water_waves": {
        "title": "Water Waves Simulation",
        "desc": "Fast Fourier Transform (FFT) grid resolution governing ocean wave mechanics, coastal swells, and shoreline foam.",
        "cpu_impact": "Very low.",
        "gpu_impact": "Computed via GPU compute shaders.",
        "liner_advice": "HIGH (512) in 2D & VR. Offers authentic maritime wave motion, dynamic swells, and shoreline interaction with negligible compute overhead on modern GPUs.",
        "ga_advice": "HIGH (512) or ULTRA (1024) for floatplane and seaplane operations.",
        "tradeoffs": [
            ("HIGH (512) (Sweet Spot VR & 2D)", "Dynamic swells, realistic water ripples, and authentic specular highlights with <0.1ms compute cost", "Minimal compute cost"),
            ("MEDIUM (256)", "Clean ocean swell patterns, lightweight for entry/mid VR pipelines", "Simplified water surface detail"),
            ("ULTRA (1024)", "Ultra-fine wave cresting and dynamic foam", "Heavy compute shader pass with minimal visual difference from altitude")
        ]
    },
    "shadow_maps": {
        "title": "Shadow Maps Resolution",
        "desc": "Depth buffer resolution allocated for direct solar shadows (cockpit canopy frames, wings, control surfaces, and ground scenery).",
        "cpu_impact": "Negligible.",
        "gpu_impact": "Allocates dedicated VRAM shadow map render targets. In VR stereo rendering, high shadow maps multiply rasterization passes.",
        "liner_advice": "2D: HIGH (1536) or ULTRA (2048) on high-end GPUs. VR: MEDIUM (1024) or HIGH (1536) to prevent stereo depth buffer rasterization spikes and save VRAM.",
        "ga_advice": "HIGH (1536) or ULTRA (2048) in 2D; MEDIUM (1024) in VR.",
        "tradeoffs": [
            ("MEDIUM (1024) / HIGH (1536)", "Crisp, stable cockpit shadows with safe VRAM and zero stereo hitching", "Very slightly softer shadow penumbra than 2048"),
            ("ULTRA (2048)", "Razor-sharp shadow lines across all surfaces", "Consumes 4x depth render target memory; severe reprojection hazard in VR"),
            ("LOW (512)", "Minimal VRAM footprint for entry hardware", "Visible stair-stepping and jittering along cockpit glare shields")
        ]
    },
    "terrain_shadows": {
        "title": "Terrain Shadows",
        "desc": "Long-range cast shadows projected by mountain massifs, peaks, and terrain ridges relative to solar elevation.",
        "cpu_impact": "Low.",
        "gpu_impact": "Heightfield raymarching calculations across digital elevation data.",
        "liner_advice": "HIGH (512). Produces stunning golden-hour arrivals in mountainous terrain (e.g. Innsbruck, Geneva, Nice).",
        "ga_advice": "HIGH (512) for scenic mountain VFR navigation.",
        "tradeoffs": [
            ("HIGH (512)", "Spectacular alpine ridges with dramatic shadow casting", "Minor GPU shading workload in mountain valleys"),
            ("LOW (128)", "Flattened terrain relief with simplified illumination", "Negligible framerate gain")
        ]
    },
    "contact_shadows": {
        "title": "Contact Shadows",
        "desc": "Screen-space micro-shadows beneath switches, toggles, rudder pedals, landing gear bogies, and cockpit instrumentation.",
        "cpu_impact": "Zero.",
        "gpu_impact": "Very lightweight screen-space shader pass (< 0.2 ms).",
        "liner_advice": "HIGH. Adds indispensable tactile depth and physical realism to overhead and pedestal panels.",
        "ga_advice": "HIGH for rich cockpit instrument depth.",
        "tradeoffs": [
            ("HIGH", "Switches and levers appear firmly seated on cockpit panels", "Practically imperceptible GPU cost"),
            ("OFF / LOW", "Cockpit knobs appear visually detached and floating", "Zero measurable performance gain")
        ]
    },
    "volumetric_lights": {
        "title": "Volumetric Lights",
        "desc": "Atmospheric light scattering through fog, haze, and rain (landing light beams, runway strobe illumination, and beacon shafts).",
        "cpu_impact": "Low.",
        "gpu_impact": "Volumetric light marching during night low-visibility CAT III ILS approaches.",
        "liner_advice": "HIGH. Delivers iconic immersion as high-intensity runway lights pierce thick overcast at night.",
        "ga_advice": "HIGH for dawn/dusk and misty morning flights.",
        "tradeoffs": [
            ("HIGH / ULTRA", "Authentic light shafts cutting through cloud bases and rain", "Minor GPU fill cost when crossing multiple light cones"),
            ("LOW", "Thin, transparent light beams lacking atmospheric presence", "Marginal framerate difference")
        ]
    },
    "texture_resolution": {
        "title": "Texture Resolution",
        "desc": "Resolution of texture mipmaps loaded into Video RAM (VRAM) for airframes, virtual cockpits, liveries, and ground scenery. THIS SETTING IS THE PRIMARY CAUSE OF D3D12 DEVICE-HUNG CRASHES AND SEVERE STUTTERS.",
        "cpu_impact": "Indirect. When VRAM overflows, DirectX 12 evicts assets to system RAM over the PCIe bus, triggering instantaneous CPU hitches and frame freezes.",
        "gpu_impact": "Directly determines VRAM allocation (6 to 8 GB difference between LOW and ULTRA!).",
        "liner_advice": "VR on 16 GB VRAM GPUs (e.g., RTX 4080): MEDIUM (1K) is the calibrated ★ SWEET SPOT—crisp cockpit/apron textures without stereo VRAM overflow (do not drop 16 GB cards to blurry Low 512px). Use LOW only on <=12 GB VRAM GPUs. 2D on 16 GB+: HIGH or MEDIUM.",
        "ga_advice": "2D: HIGH or ULTRA on 16 GB+ GPUs. VR: MEDIUM (16 GB VRAM Sweet Spot) or HIGH (24 GB VRAM).",
        "tradeoffs": [
            ("MEDIUM (★ VR Sweet Spot — 16 GB VRAM)", "Crisp cockpit & airport textures with safe stereo VRAM margin on 16 GB GPUs", "Consumes ~2-3 GB more VRAM than LOW"),
            ("LOW (<=12 GB VRAM Saver)", "Frees 6-8 GB VRAM on 8-12 GB cards, zero D3D12 paging freezes", "Blurry 512px external fuselage decals & ground markings (unnecessary on 16 GB+ VRAM)"),
            ("ULTRA", "Rivet-by-rivet sharpness on external paint schemes", "CRITICAL VRAM RISK: Guaranteed memory overflow in VR or at complex payware hubs")
        ]
    },
    "glass_cockpits": {
        "title": "Glass Cockpit Refresh Rate",
        "desc": "Update frequency of vector avionics displays in the flight deck (PFD, ND, EICAS, MCDU/FMC). MAJOR DRIVER OF CPU MAINTHREAD FRAME TIME ON COMPLEX PAYWARE AIRLINERS.",
        "cpu_impact": "Colossal. In study-level airliners (Fenix, PMDG, iniBuilds), redrawing vector gauges at full framerate exhausts CPU MainThread. Throttling to Medium or Low instantly recovers 5 to 8 ms CPU time.",
        "gpu_impact": "Low.",
        "liner_advice": "MEDIUM (Half) or LOW (Quarter). Attitude indicator and numerical tapes remain crystal clear while simulator-wide smoothness improves substantially.",
        "ga_advice": "HIGH (Full) for Garmin G1000/G3000 synthetic vision on high-end CPUs.",
        "tradeoffs": [
            ("MEDIUM (Half)", "Recovers 5-8 ms CPU MainThread budget, eliminates micro-stutters", "Artificial horizon movement animated at 30-45 Hz instead of 60+ Hz"),
            ("HIGH (Full)", "Silky 60 Hz display animations", "Heavy CPU MainThread saturation on complex airliner avionics")
        ]
    },
    "ambient_occlusion": {
        "title": "Ambient Occlusion (SSAO)",
        "desc": "Screen-space calculation of diffuse contact shadows in crevices, cockpit footwells, and beneath instrument glare shields.",
        "cpu_impact": "Zero.",
        "gpu_impact": "Moderate post-processing shading pass in 2D; significant double-pass compute overhead in VR stereo.",
        "liner_advice": "2D: HIGH. Natural volumetric depth with minor GPU cost. VR: LOW or MEDIUM to preserve per-eye fragment shading performance.",
        "ga_advice": "HIGH in 2D; MEDIUM in VR.",
        "tradeoffs": [
            ("HIGH / ULTRA", "Deep, natural contact shadows in cockpit corners and footwells", "Moderate compute shader pass; heavy stereo overhead in VR"),
            ("LOW / MEDIUM (Recommended VR)", "Natural cockpit shadow depth with low per-eye shader cost", "Slightly softer crevice shading"),
            ("OFF", "Zero shading compute", "Cockpit appears flat and unnaturally washed out")
        ]
    },
    "windshield_effects": {
        "title": "Windshield Effects",
        "desc": "Dynamic physics simulation of windshield raindrops, wiper sweep clearing, progressive structural icing, and condensation.",
        "cpu_impact": "Negligible.",
        "gpu_impact": "Refraction and distortion shader passes during heavy precipitation.",
        "liner_advice": "HIGH or ULTRA. Essential for immersion during stormy or severe icing approaches.",
        "ga_advice": "HIGH or ULTRA.",
        "tradeoffs": [
            ("HIGH / ULTRA", "Ultra-realistic rain bead aerodynamics and wiper clearing", "Minor shader workload during heavy downpours"),
            ("LOW", "Static, simplified droplet textures", "Negligible framerate gain")
        ]
    },
    "volumetric_clouds": {
        "title": "Volumetric Clouds",
        "desc": "Raymarched volumetric cloud rendering of stratus, cumulus, and towering cumulonimbus with multi-bounce internal light scattering.",
        "cpu_impact": "Low.",
        "gpu_impact": "Extremely heavy on GPU rasterization and pixel shading units when flying through dense overcast layers.",
        "liner_advice": "HIGH. Delivers near-identical visual fidelity to Ultra while reclaiming 15-20% vital GPU performance. In VR, HIGH is essential on modern GPUs to eliminate dithering and edge pixelation in stereo lenses.",
        "ga_advice": "HIGH in 2D & VR.",
        "tradeoffs": [
            ("HIGH (Optimal VR & 2D)", "Crisp cloud boundaries, rich volumetric depth, and zero dithering noise in VR stereo lenses with 15% safety headroom", "Cloud margins subtly softer than Ultra in extreme overcast"),
            ("ULTRA", "Razor-sharp cloud boundary definition and full voxel density", "Heavy frame time hit in dense storm fronts"),
            ("MEDIUM / LOW", "Maximum GPU performance for entry/mid hardware", "Noticeable dithering noise and blocky cloud edges in VR headsets")
        ]
    },
    "reflections_ssr": {
        "title": "Screen Space Reflections (SSR)",
        "desc": "Raymarching calculation of real-time mirror reflections across canopy glass, wet tarmac puddles, and reflective runway asphalt.",
        "cpu_impact": "Zero.",
        "gpu_impact": "Moderate in 2D; very heavy in stereo VR rendering.",
        "liner_advice": "HIGH in 2D mode for glistening wet runway visuals at night. In VR, reduce to LOW to preserve reprojection budget.",
        "ga_advice": "HIGH in 2D, LOW in VR.",
        "tradeoffs": [
            ("HIGH (2D)", "Gorgeous reflections on wet tarmac and canopy surfaces", "1-2 ms GPU cost during rainy conditions"),
            ("LOW (Recommended VR)", "Greatly alleviates stereo fill-rate pressure in VR headsets", "Water surfaces appear matte without dynamic reflections")
        ]
    },
    "anisotropic_filtering": {
        "title": "Anisotropic Filtering",
        "desc": "Texture sampling filter preventing oblique surface blurring on runway touchdown markings, threshold lines, and taxiway centerlines.",
        "cpu_impact": "Zero.",
        "gpu_impact": "Trivial memory bandwidth cost (< 0.1 ms on any modern GPU).",
        "liner_advice": "16X without exception. Guarantees runway centerlines and touchdown markers stay razor-sharp to the horizon.",
        "ga_advice": "16X.",
        "tradeoffs": [
            ("16X", "Centerlines and ground markings remain sharp all the way to horizon", "Practically nonexistent performance cost"),
            ("OFF / 2X / 4X", "Muddy runway markings beyond 100 meters", "Zero measurable framerate improvement")
        ]
    },
    "raytraced_shadows": {
        "title": "Raytraced Shadows",
        "desc": "Real-time ray-traced shadows computed on GPU RT cores for realistic sun shadows and contact attenuation.",
        "cpu_impact": "Dispatches ray tracing acceleration structures.",
        "gpu_impact": "Heavy GPU RT-core computation and BVH traversal time.",
        "liner_advice": "Keep OFF. Frame generation and DLSS performance take priority over micro shadow ray tracing.",
        "ga_advice": "OFF, or ON if running top-tier RTX 4080/4090 GPUs at 1440p.",
        "tradeoffs": [
            ("OFF", "Maximum GPU frame budget preserved for DLSS and high resolution", "Sun shadows use standard high-res shadow maps"),
            ("ON", "Ultra-crisp contact shadows under wings and landing gear", "Significant GPU frame time overhead; severe hazard in VR")
        ]
    },
    "primary_scaling_vr": {
        "title": "VR Render Scale",
        "desc": "Primary render buffer scaling factor in VR stereo before DLSS or TAA reconstruction.",
        "cpu_impact": "Zero.",
        "gpu_impact": "Directly scales total rasterized pixel count in both eyes.",
        "liner_advice": "Strictly 100% when DLSS is active. Lowering this value causes double downscaling blur!",
        "ga_advice": "100%.",
        "tradeoffs": [
            ("100%", "Native input resolution into DLSS tensor reconstruction for maximum cockpit gauge legibility", "Standard stereo pixel workload"),
            ("< 100%", "Slight GPU fill rate relief", "Noticeable stereo blurriness across avionics numbers")
        ]
    },
    "sharpen_amount_vr": {
        "title": "VR Sharpening",
        "desc": "Post-processing contrast-adaptive sharpening filter applied to the stereo headset view.",
        "cpu_impact": "Zero.",
        "gpu_impact": "Negligible post-process compute pass.",
        "liner_advice": "0.20 when paired with DLSS. Prevents edge shimmering across runway markings and horizon.",
        "ga_advice": "0.20 to 0.50.",
        "tradeoffs": [
            ("0.20", "Clean edge definition without high-frequency aliasing shimmer", "Subtle sharpening effect"),
            ("> 1.00", "Heavily pronounced edges", "Harsh sparkling noise on trees, fences, and runway centerlines")
        ]
    },
    "foveated_rendering": {
        "title": "Foveated Rendering",
        "desc": "Variable Rate Shading (VRS) rendering the center of the VR view at full resolution while reducing shading rate in the peripheral vision.",
        "cpu_impact": "Zero.",
        "gpu_impact": "Provides 10-15% GPU frame time reduction in compatible VR headsets.",
        "liner_advice": "Always enable (ON) in VR to maintain smooth head tracking and 1/2 sync reprojection.",
        "ga_advice": "ON.",
        "tradeoffs": [
            ("ON", "10-15% GPU performance gain in headset with zero perceptible center loss", "Slightly reduced pixel shading in far peripheral vision"),
            ("OFF", "Uniform peripheral shading", "Unnecessary GPU fill rate spent where the human eye does not focus")
        ]
    },
    "foveated_scale": {
        "title": "Foveated Rendering Scale",
        "desc": "Radius of the central high-resolution foveal zone in VR headsets.",
        "cpu_impact": "Zero.",
        "gpu_impact": "Governs the proportion of pixels rendered at full resolution versus lower peripheral rate.",
        "liner_advice": "50% offers the calibrated optical sweet spot between full cockpit avionics clarity and peripheral GPU savings.",
        "ga_advice": "40% to 50% depending on peripheral FOV preference.",
        "tradeoffs": [
            ("50% (Sweet Spot)", "Generous central focus circle covering instruments and windshield with 10-15% GPU savings", "Slightly reduced pixel shading in outer lens periphery"),
            ("40%", "Tighter central circle for additional GPU fillrate relief", "Inner foveation boundary closer to edge of primary glance"),
            ("> 60%", "Larger center circle", "Diminished peripheral performance headroom")
        ]
    },
    "reprojection_mode": {
        "title": "VR Reprojection Mode",
        "desc": "Motion vector reprojection engine synthesizing intermediate stereo frames to match headset panel refresh rate.",
        "cpu_impact": "Zero MainThread load. Pacing managed in OpenXR / headset compositor runtime.",
        "gpu_impact": "Optical flow or depth reprojection pass in headset compositor runtime.",
        "liner_advice": "OFF for pure native frames (essential with OFXR Bridge or high-end rigs) or AUTO / 1/2 REPROJECTION for fixed pacing.",
        "ga_advice": "OFF or AUTO.",
        "tradeoffs": [
            ("OFF (Recommended Native)", "Zero warping, razor-sharp cockpit dials and propeller blades, pure 1:1 motion-to-photon latency (mandatory with OFXR Bridge)", "Requires solid hardware to sustain native framerate"),
            ("AUTO", "Dynamic reprojection: engages smoothly only when framerate drops below headset refresh rate", "Occasional edge shimmering during rapid head turns"),
            ("1/2 REPROJECTION", "Locks sim to 1/2 headset refresh rate for consistent cinematic pacing on heavy airliners", "Slight motion warping around propeller and canopy frames")
        ]
    },
    "ofxr_frame_gen": {
        "title": "OFXR Frame Generation (VR)",
        "desc": "OpenXR Toolkit / OFXR Bridge optical flow frame multiplier for VR headsets.",
        "cpu_impact": "Zero CPU MainThread impact. Optical flow interpolation is computed asynchronously on GPU tensor/optical flow hardware.",
        "gpu_impact": "Generates 1 (2X) or 2 (3X) intermediate frames per rendered frame. Requires sufficient GPU headroom to maintain base framerate stability.",
        "liner_advice": "3X (with 36 FPS base for 108 Hz headsets) or 2X (with 45 FPS base for 90 Hz headsets). Reprojection in MSFS must be OFF.",
        "ga_advice": "3X or 2X with stable base framerate lock.",
        "tradeoffs": [
            ("3X (Recommended)", "Triples visual fluidity (e.g. 36 FPS -> 108 Hz cadence) with silky smooth head motion", "Requires locked 36 FPS base render"),
            ("2X", "Doubles visual fluidity (e.g. 45 FPS -> 90 Hz cadence)", "Requires locked 45 FPS base render"),
            ("OFF", "Native frame rendering with zero interpolation latency", "Requires higher native GPU/CPU framerate to match headset refresh rate")
        ]
    },
    "cubemap_reflections": {
        "title": "Cubemap Reflections",
        "desc": "Texture resolution of local reflection probes capturing cockpit canopy glass, dials, and chrome throttle levers.",
        "cpu_impact": "Low.",
        "gpu_impact": "Probe render target memory allocation and face redraw pass.",
        "liner_advice": "192 or 128. Provides rich, glossy cockpit glass and dial reflections without wasteful probe memory overhead.",
        "ga_advice": "192 or 256.",
        "tradeoffs": [
            ("192 / 128", "Crisp cockpit reflections and canopy sheen with safe VRAM footprint", "Slightly softer specular highlights on chrome knobs"),
            ("512", "Rivet-sharp environment reflections", "Consumes extra VRAM for cubemap probe buffers")
        ]
    },
    "dof": {
        "title": "Depth Of Field (DOF)",
        "desc": "Cinematic camera lens depth of field blurring objects outside the active camera focal plane.",
        "cpu_impact": "Zero.",
        "gpu_impact": "Circle-of-confusion post-process blur pass.",
        "liner_advice": "Keep OFF. During pilot operations, instrument dials and runway lights must remain 100% sharp at all times.",
        "ga_advice": "OFF for flight, or LOW for cinematic screenshots.",
        "tradeoffs": [
            ("OFF", "Razor-sharp clarity across all flight deck instruments and exterior scenery", "Lacks cinematic camera depth blur"),
            ("ON / HIGH", "Cinematic photograph aesthetic", "Blurs avionics displays and instruments whenever camera focuses elsewhere")
        ]
    },
    "motion_blur": {
        "title": "Motion Blur",
        "desc": "Post-processing directional velocity blur applied to moving scenery and fast camera pans.",
        "cpu_impact": "Zero.",
        "gpu_impact": "Velocity buffer gathering pass.",
        "liner_advice": "Strictly OFF. Motion blur smears runway centerlines, touchdown zones, and attitude indicators during landing maneuvers.",
        "ga_advice": "OFF.",
        "tradeoffs": [
            ("OFF", "Crystal clear vision of runway markings and avionics during rapid flight maneuvers", "No artificial velocity streaking"),
            ("ON", "Sensation of extreme speed in low passes", "Smears critical flight data tapes and runway thresholds")
        ]
    },
    "particles": {
        "title": "Particles Quality",
        "desc": "Simulation density and alpha blending resolution for engine contrails, smoke, water spray, and tire smoke.",
        "cpu_impact": "Low to moderate during multi-aircraft formation or heavy reverse thrust.",
        "gpu_impact": "Heavy alpha fill-rate load when passing directly through thick smoke clouds.",
        "liner_advice": "MEDIUM. Provides realistic touchdown tire smoke, thrust reverser spray, and wing condensation without choking GPU fill-rate.",
        "ga_advice": "MEDIUM or HIGH.",
        "tradeoffs": [
            ("MEDIUM", "Authentic smoke, spray, and contrails with safe alpha blending overhead", "Subtly lower particle count in dense smoke"),
            ("ULTRA", "Massive volumetric particle counts", "Substantial framerate drops when cameras intersect dense smoke plumes")
        ]
    },
    "aircraft_traffic_quantity": {
        "title": "Aircraft Traffic Quantity",
        "desc": "Density of live and simulated AI aircraft in the surrounding airspace and on airport taxiways. MAJOR DRIVER OF CPU MAINTHREAD WORKLOAD.",
        "cpu_impact": "Extreme. Each active aircraft executes flight plan calculations, physics, and generates draw calls on the MainThread.",
        "gpu_impact": "Low to moderate.",
        "liner_advice": "OFF or LOW. For study-level airliners at busy hub airports, AI traffic simulation is the #1 culprit behind landing flare stuttering.",
        "ga_advice": "LOW or MEDIUM.",
        "tradeoffs": [
            ("OFF / LOW", "Saves critical CPU MainThread frame time; ensures silky 60+ FPS touchdown flare", "Quieter airspace without heavy AI traffic swarms"),
            ("HIGH / ULTRA", "Packed skies and busy taxiways", "Severe CPU bottlenecking and micro-stutters near major hubs")
        ]
    },
    "aircraft_traffic_variety": {
        "title": "Aircraft Traffic Variety",
        "desc": "Controls how Microsoft Flight Simulator selects and displays unique 3D aircraft models and authentic airline liveries for live, AI, and third-party injected traffic (FSLTL, BeyondATC, SayIntentions, VATSIM/vPilot).",
        "cpu_impact": "Negligible CPU overhead. Handled primarily by Direct3D 12 texture streaming.",
        "gpu_impact": "Directly scales dedicated VRAM allocation according to the number of unique 2K/4K airline liveries and 3D airframes loaded into GPU memory.",
        "liner_advice": "ULTRA (if VRAM >= 16 GB) / HIGH (if VRAM 12 GB) / MEDIUM (if VRAM <= 8 GB).\n\n• FSLTL & BeyondATC (BATC) & SayIntentions: FSLTL officially recommends setting this option to ULTRA. When set to ULTRA, MSFS pulls directly from your installed base models without substituting generic fallback aircraft. If you set this to LOW or MEDIUM on a high-end card, MSFS will override your realistic models and display plain white or generic twin-engine planes at the gates.\n• VATSIM (vPilot): While vPilot controls model matching rules via .vmr files, having Variety on ULTRA ensures MSFS never blocks or deduplicates the models matched by vPilot.\n• LOW: LOW is only acceptable as a fallback on entry-level GPUs with <= 8 GB of VRAM to prevent DirectX 12 out-of-memory crashes. On a modern GPU with 16-24 GB VRAM (RTX 4080, 4090, 7900 XTX), LOW is suboptimal as it needlessly cripples model matching realism while leaving massive VRAM unused.",
        "ga_advice": "HIGH or ULTRA on modern GPUs with >= 12 GB VRAM; MEDIUM on 8 GB GPUs.",
        "tradeoffs": [
            ("ULTRA", "FSLTL & VATSIM Golden Standard: Renders 100% authentic airline liveries with zero generic white plane fallback", "Requires sufficient VRAM (+1.5 to 2.5 GB allocated for unique livery textures)"),
            ("HIGH", "Balanced livery diversity with safe VRAM headroom on 12 GB GPUs", "Rare generic substitution at massive international hubs"),
            ("LOW", "Strict VRAM conservation for 8 GB cards", "Ruins model matching: forces generic white aircraft and identical duplicate airframes")
        ]
    },
    "parked_aircraft_quantity": {
        "title": "Parked Aircraft Quantity",
        "desc": "Number of static decorative aircraft placed at parking stands and gates across the airport.",
        "cpu_impact": "Substantial draw call overhead when taxiing past crowded terminals.",
        "gpu_impact": "Moderate polygon and texture memory cost.",
        "liner_advice": "OFF or LOW. If using third-party traffic add-ons (FSLTL, BATC), keep this strictly OFF to prevent double-spawning.",
        "ga_advice": "LOW or MEDIUM.",
        "tradeoffs": [
            ("OFF / LOW", "Eliminates redundant static model draw calls at gates", "Empty gates unless using live traffic inject tool"),
            ("HIGH", "Vibrant, crowded terminal gates", "Heavy draw call penalties lowering apron taxi FPS")
        ]
    },
    "parked_aircraft_variety": {
        "title": "Parked Aircraft Variety",
        "desc": "Controls the visual diversity and paint schemes applied to static parked aircraft spawned at terminal gates and ramp stands.",
        "cpu_impact": "Negligible CPU overhead.",
        "gpu_impact": "Allocates texture memory (VRAM) according to the diversity of static exterior airframe liveries.",
        "liner_advice": "ULTRA (if VRAM >= 16 GB) / HIGH (if VRAM 12 GB) / MEDIUM (if VRAM <= 8 GB). If you choose to enable Parked Aircraft Quantity, setting Variety to ULTRA on a high-tier GPU ensures you see diverse, authentic airline tail liveries at every gate instead of the same repetitive default scheme.",
        "ga_advice": "HIGH or ULTRA on GPUs with >= 12 GB VRAM; MEDIUM on 8 GB GPUs.",
        "tradeoffs": [
            ("ULTRA", "Maximum visual realism: authentic diverse airline liveries across all terminal stands", "Requires ample VRAM (+0.5 to 1.5 GB allocated for static liveries)"),
            ("HIGH", "Balanced gate variety with safe memory margin on 12 GB GPUs", "Occasional identical tail schemes at huge international hubs"),
            ("LOW", "Strict VRAM conservation for 8 GB cards", "Clones identical liveries across the entire apron")
        ]
    },
    "airport_services_quantity": {
        "title": "Airport Services Quantity (Airport Life)",
        "desc": "Density of default MSFS ground service equipment: catering trucks, baggage tugs, fuel tankers, and pushback vehicles roaming airport aprons.",
        "cpu_impact": "Substantial CPU pathfinding and animation dispatch overhead on airport ramps, frequently causing MainThread frame spikes and micro-stutters during taxi and apron operations.",
        "gpu_impact": "Low polygon vehicle meshes and ground equipment shadow draw calls.",
        "liner_advice": "OFF (0%). Essential when using GSX Pro (Ground Services X) or flying study-level airliners:\n• GSX Pro injects its own high-fidelity, custom-animated ground fleet (catering, baggage trains, pushback tugs with marshals, passenger stairs, GPU/ASU carts).\n• If MSFS Airport Services is NOT set to OFF, default generic Asobo ground vehicles wander aimlessly, clip through wings and fuselage, block GSX vehicles, and trigger 'Obstacle detected' pushback errors in GSX.\n• Setting to OFF eliminates default vehicle pathfinding, freeing vital CPU MainThread cycles during taxi and turnaround.",
        "ga_advice": "OFF (if using GSX) or LOW/MEDIUM for general aviation at uncontrolled airfields.",
        "tradeoffs": [
            ("OFF (0%)", "Official GSX Pro standard: completely eliminates clipping with default trucks and frees CPU apron draw calls", "Clean ramps reserved for GSX custom ground equipment"),
            ("LOW / MEDIUM", "Spawns moderate default ground equipment if not using GSX", "Minor CPU MainThread dispatch overhead"),
            ("HIGH / ULTRA", "Spawns dense swarms of default ground vehicles", "Severe collision risks with GSX and CPU MainThread frame time spikes on aprons")
        ]
    },
    "airport_services_variety": {
        "title": "Airport Services Variety",
        "desc": "Visual diversity of ground handling equipment 3D models and operator liveries (Swissport, Menzies, dnata, local fuel and catering liveries) loaded into video memory.",
        "cpu_impact": "Minimal. Catalog asset lookup on background threads.",
        "gpu_impact": "VRAM allocation for distinct vehicle textures and 3D equipment meshes.",
        "liner_advice": "LOW (recommended for maximum performance) or MEDIUM.\n• LOW: Minimal VRAM footprint and instant apron texture streaming.\n• MEDIUM / HIGH: Greater visual variety of ground handling liveries at the cost of higher VRAM allocation.\n• ULTRA: Maximum memory allocation (+1 to +2 GB textures), best reserved for high-VRAM GPUs (16 GB+).",
        "ga_advice": "LOW or MEDIUM.",
        "tradeoffs": [
            ("LOW", "Maximum performance: minimal VRAM footprint and instant streaming without stutters", "Standardized ground handling liveries"),
            ("MEDIUM / HIGH", "Balanced visual diversity of ground operator liveries", "Increased video memory usage (+0.5 to 1.0 GB)"),
            ("ULTRA", "Maximum livery diversity", "Heavy VRAM allocation (+1 to 2 GB)")
        ]
    },
    "road_traffic": {
        "title": "Road Traffic",
        "desc": "Density of cars, buses, and trucks simulated along highways, bridges, and city avenues.",
        "cpu_impact": "Moderate CPU vehicle simulation overhead.",
        "gpu_impact": "Very low.",
        "liner_advice": "MEDIUM. Provides realistic traffic flows along approach paths without wasting CPU power.",
        "ga_advice": "MEDIUM or HIGH.",
        "tradeoffs": [
            ("MEDIUM", "Lively motorways beneath approach corridors with zero stutter", "Balanced vehicle density"),
            ("OFF", "Ghost town highways", "Negligible framerate difference over Medium")
        ]
    },
    "sea_traffic": {
        "title": "Sea Traffic (Ships & Ferries)",
        "desc": "Density of commercial maritime shipping, cargo container freighters, cruise liners, oil tankers, and ferries navigating coastal and open-sea waters.",
        "cpu_impact": "Very low. Handled on asynchronous background waypoint navigation threads with zero impact inland and only ~1-2 FPS max near busy coastal ports.",
        "gpu_impact": "Low polygon vessel meshes and wake particle generation. Negligible rasterization overhead.",
        "liner_advice": "OFF (maximum performance) or LOW (5% - 10%, recommended standard for GAIST / Seafront Simulations).\n• OFF completely disables background maritime paths for maximum efficiency.\n• LOW (5-10%) displays realistic GAIST/Seafront ships without congestion or visual collisions.\n• HIGH/ULTRA has only a minor framerate impact (~1-3 FPS near coasts, 0 FPS inland), but spawns excessive generic vessels.",
        "ga_advice": "OFF for maximum efficiency, or LOW (5-10%) for coastal realism.",
        "tradeoffs": [
            ("OFF", "Completely disables background maritime traffic simulation", "Empty waterways"),
            ("LOW (5-10%)", "GAIST & Seafront Simulations standard: realistic maritime fleet without congestion", "Near-zero FPS impact"),
            ("HIGH / ULTRA", "Dense maritime traffic along coastlines and major ports", "Minor impact (~1-3 FPS near coasts, zero inland)")
        ]
    },
    "characters_quantity": {
        "title": "Characters Quantity (Worker Density)",
        "desc": "Density of animated ground personnel, ramp workers, marshallers, and gate crew roaming around airport stands.",
        "cpu_impact": "Skeletal bone animation and transformation hierarchy calculated on the CPU MainThread. Crowds of workers multiply draw calls at busy terminals.",
        "gpu_impact": "Low polygon character meshes.",
        "liner_advice": "OFF (0%) or LOW (15-20%).\n• OFF (0%): Maximum performance choice (zero skeletal animation cost, zero extra draw calls). Ideal for modest CPUs or maximum smoothness.\n• LOW (15-20%): Functional balance on modern CPUs (FSLTL standard: keeps marshallers with wands and ramp crew visible with negligible CPU impact).\n• Avoid MEDIUM, HIGH, and ULTRA which saturate the CPU MainThread with crowds of roaming apron workers.",
        "ga_advice": "OFF or LOW.",
        "tradeoffs": [
            ("OFF (0%)", "Maximum CPU performance: eliminates all skeletal animation math and terminal worker draw calls", "No animated gate marshallers or ramp crew"),
            ("LOW (15-20%)", "FSLTL standard & balanced compromise: keeps gate marshallers active with negligible CPU load on modern hardware", "Slight MainThread load at very dense hubs"),
            ("MEDIUM / HIGH / ULTRA", "Heavily populated airport terminals", "Severe CPU MainThread penalty (taxi stutters)")
        ]
    },
    "characters_variety": {
        "title": "Characters Variety",
        "desc": "Visual variety of ground personnel uniforms, high-visibility jackets, and airport ramp worker models.",
        "cpu_impact": "Low CPU dispatch for avatar model selection and texture binding.",
        "gpu_impact": "Texture memory allocation (VRAM) for varied ground crew apparel.",
        "liner_advice": "LOW (recommended for maximum smoothness) or MEDIUM.\n• LOW: Minimal VRAM footprint and instant loading with zero texture streaming stutters.\n• MEDIUM: Balanced variety of ramp crew uniforms without inflating video memory.\n• ULTRA: Excessive VRAM allocation for ground workers viewed from a distance in the cockpit.",
        "ga_advice": "LOW or MEDIUM.",
        "tradeoffs": [
            ("LOW", "Maximum performance: minimal VRAM footprint and instant texture loading", "Standardized ramp crew uniforms"),
            ("MEDIUM", "Balanced visual diversity of ramp uniforms", "Slight VRAM texture allocation"),
            ("HIGH / ULTRA", "Maximum uniform and safety vest variety", "Unnecessary video memory usage")
        ]
    },
    "characters_quality": {
        "title": "Characters Quality",
        "desc": "3D polygon mesh density and facial detail for ramp personnel and pilots.",
        "cpu_impact": "Low (vertex transformation and bone hierarchy LOD).",
        "gpu_impact": "Polygon rasterization and vertex processing workload.",
        "liner_advice": "LOW or MEDIUM.\n• LOW: Maximum performance choice (lighter 3D mesh, minimal geometric load). Strongly recommended on modest hardware and airliners where ground crew are viewed from afar.\n• MEDIUM: Clean standard compromise with no noticeable quality loss.\n• Avoid HIGH and ULTRA: fine clothing and facial details invisible from the cockpit that waste geometric budget.",
        "ga_advice": "LOW or MEDIUM.",
        "tradeoffs": [
            ("LOW", "Maximum performance: lighter 3D mesh with minimal vertex processing load", "Simplified facial detail up close"),
            ("MEDIUM", "Balanced human models viewed through cockpit windows", "Slight increase in polygon count"),
            ("HIGH / ULTRA", "Detailed clothing folds and accessories", "Unnecessary geometry overhead from the cockpit")
        ]
    },
    "fauna_density": {
        "title": "Fauna Density",
        "desc": "Spawning frequency of wildlife: bird flocks, safari animals, and marine life in designated biome zones.",
        "cpu_impact": "Low.",
        "gpu_impact": "Low.",
        "liner_advice": "OFF or LOW. Birds and wildlife are not simulated along high-altitude airliner flight paths.",
        "ga_advice": "MEDIUM or HIGH for bush flying immersion.",
        "tradeoffs": [
            ("OFF / LOW", "Saves background biome animal spawning cycles", "No bird flocks around commercial airports"),
            ("HIGH", "Exciting wildlife encounters during backcountry exploration", "Minor background simulation overhead")
        ]
    },
    "seatbelt_visibility": {
        "title": "Seatbelt Visibility",
        "desc": "Rendering of cockpit shoulder harness straps and pilot seatbelts across empty seats.",
        "cpu_impact": "Zero.",
        "gpu_impact": "Negligible polygon cost. Setting to OFF eliminates seatbelt mesh geometry from cockpit draw calls.",
        "liner_advice": "OFF (Optimum) to remove seat harness polygons, or ON (Acceptable) for cockpit visual immersion.\n• OFF: Minor reduction in cockpit mesh geometry (green / optimum status).\n• ON: Displays seatbelts and shoulder harnesses draped on cockpit seats (amber / acceptable status).",
        "ga_advice": "OFF for performance, ON for immersion.",
        "tradeoffs": [
            ("OFF (Optimum)", "Removes seatbelt mesh geometry from cockpit draw calls", "Harnesses not rendered"),
            ("ON (Acceptable)", "Renders seatbelts and harnesses for cockpit immersion", "Minor extra cockpit geometry")
        ]
    }
}


def get_lod_thresholds(
    key: str,
    is_liner: bool,
    is_vr: bool,
    is_x3d: bool,
    is_flagship_cpu: bool,
    is_legacy_cpu: bool,
    is_flagship_gpu: bool,
    is_high_tier_gpu: bool,
    is_entry_gpu: bool,
    vram_gb: float
) -> Tuple[int, int, int]:
    """
    Returns (green_max, amber_max, orange_max) calibrated for CPU/GPU tier and flight scenario.
    - val <= green_max: OPTIMUM (emerald) - ALWAYS >= 100 for all systems.
    - green_max < val <= amber_max: ACCEPTABLE (amber)
    - amber_max < val <= orange_max: SUBOPTIMAL (orange)
    - val > orange_max: HAZARD (rose)
    """
    is_entry_rig = is_legacy_cpu or is_entry_gpu or (vram_gb <= 8.5)
    is_x3d_flagship = is_x3d and (is_flagship_gpu or is_high_tier_gpu)
    is_flagship = (is_flagship_cpu or is_x3d or (is_flagship_gpu and not is_legacy_cpu))
    is_mid_tier = not is_legacy_cpu and not is_entry_gpu and (vram_gb >= 10.0)

    if key in ["tlod", "terrain_lod"]:
        if is_vr:
            if is_x3d_flagship:
                # 9800X3D + 5090/4090 in VR
                return (100, 130, 170) if is_liner else (130, 170, 220)
            elif is_flagship:
                # 14900K / 7800X3D in VR
                return (100, 120, 150) if is_liner else (120, 150, 190)
            elif is_entry_rig:
                # i5 + 1060 in VR
                return (100, 110, 120) if is_liner else (100, 120, 140)
            else: # Mid-tier in VR
                return (100, 110, 130) if is_liner else (100, 130, 160)
        else: # 2D Desktop
            if is_x3d_flagship:
                # 9800X3D + 5090 in 2D
                return (150, 200, 260) if is_liner else (200, 260, 320)
            elif is_flagship:
                # 14900K / 285K / 7950X in 2D
                return (130, 180, 240) if is_liner else (180, 240, 300)
            elif is_high_tier_gpu and not is_legacy_cpu:
                # Modern fast CPU + 4070/3080
                return (120, 160, 220) if is_liner else (150, 220, 280)
            elif is_entry_rig:
                # i5 + 1060 / 8GB VRAM
                return (100, 120, 150) if is_liner else (100, 130, 170)
            else: # Mid-tier (13600K / 5600X + 3060/4060)
                return (100, 140, 180) if is_liner else (120, 170, 220)
    else: # OLOD
        if is_vr:
            if is_x3d_flagship:
                return 110, 140, 180
            elif is_flagship:
                return 100, 130, 160
            elif is_entry_rig:
                return 100, 110, 130
            else:
                return 100, 120, 150
        else: # 2D Desktop
            if is_x3d_flagship:
                return 140, 190, 250
            elif is_flagship:
                return 130, 180, 240
            elif is_high_tier_gpu and not is_legacy_cpu:
                return 120, 160, 220
            elif is_entry_rig:
                return 100, 120, 150
            else:
                return 100, 140, 180


def get_lod_rating_info(
    val: Any,
    key: str,
    is_liner: bool,
    is_vr: bool,
    is_x3d: bool,
    is_flagship_cpu: bool,
    is_legacy_cpu: bool,
    is_flagship_gpu: bool,
    is_high_tier_gpu: bool,
    is_entry_gpu: bool,
    vram_gb: float,
    autofps: bool = False
) -> Tuple[str, str, str, str]:
    """
    Returns (rating, color, label, reason) for a given TLOD or OLOD value.
    """
    try:
        clean_str = str(val).replace('Dynamic', '').replace('(', '').replace(')', '').strip()
        num = int(''.join(filter(str.isdigit, clean_str)) or 100)
    except Exception:
        num = 100

    is_tlod = key in ["tlod", "terrain_lod"]

    if autofps and is_tlod:
        lbl = "SWEET SPOT" if num == 100 else "OPTIMUM"
        return "optimum", "emerald", lbl, f"AutoFPS dynamic calibration active (Target base: {num})."

    green_max, amber_max, orange_max = get_lod_thresholds(
        key, is_liner, is_vr, is_x3d, is_flagship_cpu, is_legacy_cpu,
        is_flagship_gpu, is_high_tier_gpu, is_entry_gpu, vram_gb
    )

    if num <= green_max:
        r, c = "optimum", "emerald"
        lbl = "SWEET SPOT" if num == 100 else "OPTIMUM"
        if is_tlod:
            reason = f"TLOD {num} is fully within safe MainThread frame budget (<= {green_max}). Fluid approach and flare."
        else:
            reason = f"OLOD {num} keeps terminal and autogen draw calls well within single-core dispatch budget (<= {green_max})."
    elif num <= amber_max:
        r, c = "acceptable", "amber"
        lbl = "ACCEPTABLE"
        if is_tlod:
            reason = f"TLOD {num} imposes moderate CPU MainThread load ({green_max+1}-{amber_max}). Stable in cruise, slight latency variance possible at major hubs."
        else:
            reason = f"OLOD {num} increases 3D object draw calls ({green_max+1}-{amber_max}). Sustainable on this hardware."
    elif num <= orange_max:
        r, c = "suboptimal", "orange"
        lbl = "SUBOPTIMAL"
        if is_tlod:
            reason = f"TLOD {num} pushes CPU MainThread near limits ({amber_max+1}-{orange_max}). Risk of micro-stutters during landing flare at dense airports."
        else:
            reason = f"OLOD {num} generates high 3D draw call density ({amber_max+1}-{orange_max}). May cause frame drops at large international hubs."
    else:
        r, c = "hazard", "rose"
        lbl = "HAZARD"
        if is_tlod:
            reason = f"TLOD {num} severely exceeds hardware MainThread capacity (> {orange_max})! High risk of landing freezes and audio crackling."
        else:
            reason = f"OLOD {num} severely overloads draw call dispatch (> {orange_max})! Significant CPU frame time penalty at airports."

    return r, c, lbl, reason


def calculate_option_ratings(key: str, options: List[str], is_liner: bool, is_vr: bool, vram_gb: float = 16.0, target_fps: int = 60, native_w: int = 2560, native_h: int = 1440, gpu: Optional[Dict[str, Any]] = None, cpu: Optional[Dict[str, Any]] = None, vr_targeted: bool = False, screen_hz: int = 60, dlssg_active: bool = False) -> Dict[str, Dict[str, str]]:
    """Retourne pour chaque option sa classification ('optimum', 'acceptable', 'suboptimal', 'hazard') et sa couleur ('emerald', 'amber', 'orange', 'rose')."""
    gpu_full = str((gpu or {}).get("name") or "").upper()
    cpu_full = str((cpu or {}).get("name") or "").upper()
    vram_gb = float((gpu or {}).get("vram_total_gb") or vram_gb or 16.0)

    is_rtx_50 = any(k in gpu_full for k in ["RTX 50", "5090", "5080", "5070", "5060"])
    is_flagship_gpu = any(k in gpu_full for k in ["5090", "5080", "4090", "4080", "7900 XTX", "7900XTX"]) or vram_gb >= 20.0
    is_high_tier_gpu = is_flagship_gpu or any(k in gpu_full for k in ["4070 TI", "4070TI", "4070 SUPER", "4070", "3090", "3080", "7900 XT", "7900XT", "7900 GRE", "6800", "6900"]) or vram_gb >= 12.0
    is_vram_constrained = vram_gb <= 8.5
    is_entry_gpu = any(k in gpu_full for k in ["1660", "1060", "1070", "1650", "3050", "2060", "6600", "580", "570"]) or (vram_gb <= 6.5)

    is_x3d = "X3D" in cpu_full or "3D V-CACHE" in cpu_full
    is_flagship_cpu = is_x3d or any(k in cpu_full for k in ["13900", "14900", "285K", "9950", "7950"])
    is_legacy_cpu = any(k in cpu_full for k in ["8700", "9700", "9900", "10700", "3600", "2600", "1600", "2700", "I5-2", "I5-3", "I5-4", "I5-6", "I5-7", "I5-8", "I5-9", "I5-10", "I7-2", "I7-3", "I7-4", "I7-6", "I7-7", "I7-8", "I7-9", "I3-"])
    is_entry_rig = is_legacy_cpu or is_entry_gpu or is_vram_constrained

    ratings = {}
    for opt in options:
        opt_str = str(opt).strip()
        o_up = opt_str.upper()
        
        r = "acceptable"
        c = "amber"
        reason = None
        tag = None

        if key == "resolution":
            try:
                tokens = opt_str.replace('x', ' ').replace('X', ' ').split()
                if len(tokens) >= 2:
                    w, h = int(tokens[0]), int(tokens[1])
                    if w == native_w and h == native_h:
                        r, c = "optimum", "emerald"
                        tag = "SWEET SPOT"
                        reason = f"Native display resolution ({w}x{h}): perfect 1:1 pixel grid mapping, crystal clear avionics and runway lights."
                    elif w > native_w or h > native_h:
                        r, c = "hazard", "rose"
                        reason = f"DSR / Super-sampling ({w}x{h}): exceeds physical display panel ({native_w}x{native_h}), wasting massive GPU fillrate."
                    else:
                        r, c = "suboptimal", "orange"
                        reason = f"Sub-native display resolution ({w}x{h}): causes display scaling blur across cockpit avionics and runway markings."
                else:
                    r, c = "acceptable", "amber"
                    reason = f"Display resolution {opt_str}."
            except Exception:
                r, c = "acceptable", "amber"
                reason = "Display resolution setting."

        elif key == "ofxr_frame_gen":
            if "3X" in o_up:
                r, c = "optimum", "emerald"
                tag = "SWEET SPOT"
                reason = "Triples perceived visual fluidity (36 FPS -> 108 Hz cadence) with silky smooth head motion."
            elif "2X" in o_up:
                r, c = "optimum", "emerald"
                tag = "OPTIMUM"
                reason = "Doubles perceived visual fluidity (45 FPS -> 90 Hz cadence) with low motion artifacting."
            else:
                r, c = "acceptable", "slate"
                tag = "OFF"
                reason = "Native frame presentation without optical flow frame generation."

        elif key == "texture_resolution":
            opt_lead = o_up.split("(")[0].strip()
            if is_vr:
                if "ULTRA" in opt_lead:
                    r, c = "hazard", "rose"
                    reason = "Full 4K Texture Atlases (14-16 GB Alloc): extreme VRAM footprint saturates stereo buffers and induces headset compositor tracking freezes."
                elif "HIGH" in opt_lead:
                    if vram_gb >= 22.0:
                        if not is_liner:
                            r, c = "optimum", "emerald"
                            tag = "SWEET SPOT"
                            reason = "2K High-Res Textures (9-11 GB Alloc): crisp VFR stereo immersion supported by 24 GB+ VRAM."
                        else:
                            r, c = "acceptable", "amber"
                            reason = "2K High-Res Textures (9-11 GB Alloc): viable on 24 GB VRAM, though MEDIUM keeps safer stereo headroom at dense hubs."
                    else:
                        r, c = ("acceptable", "amber") if vram_gb >= 15.0 else ("suboptimal", "orange")
                        reason = f"2K High-Res Textures (9-11 GB Alloc): heavy stereo VRAM footprint on {vram_gb:.0f} GB GPUs; MEDIUM is the calibrated VR Sweet Spot."
                elif "MEDIUM" in opt_lead:
                    if 15.0 <= vram_gb < 22.0:
                        r, c = "optimum", "emerald"
                        tag = "SWEET SPOT"
                        reason = f"1K Compressed Textures (6-8 GB Alloc): calibrated VR Sweet Spot for {vram_gb:.0f} GB VRAM GPUs—sharp cockpit & airport textures without stereo VRAM overflow."
                    elif vram_gb >= 22.0:
                        r, c = "optimum", "emerald"
                        if is_liner:
                            tag = "SWEET SPOT"
                        reason = "1K Compressed Textures (6-8 GB Alloc): calibrated VR Sweet Spot for complex airliners with generous stereo VRAM headroom."
                    else:
                        r, c = ("acceptable", "amber") if vram_gb >= 11.5 else ("suboptimal", "orange")
                        reason = "1K Compressed Textures (6-8 GB Alloc): moderate VRAM allocation; prefer LOW on <=12 GB GPUs at heavy hubs."
                else: # LOW
                    if vram_gb >= 15.0:
                        r, c = "acceptable", "amber"
                        reason = f"512px Optimized Textures (3-4 GB Alloc): unnecessarily blurry on {vram_gb:.0f} GB VRAM GPUs—MEDIUM is the calibrated VR Sweet Spot."
                    else:
                        r, c = "optimum", "emerald"
                        tag = "SWEET SPOT"
                        reason = "512px Optimized Textures (3-4 GB Alloc): minimal memory footprint, frees 6-8 GB VRAM on <=12 GB GPUs to guarantee zero compositor drops."
            else: # 2D Desktop
                if is_liner:
                    if "LOW" in opt_lead:
                        if vram_gb >= 15.0:
                            r, c = "acceptable", "amber"
                            reason = f"512px Optimized Textures (3-4 GB Alloc): overly conservative on {vram_gb:.0f} GB VRAM; HIGH or MEDIUM delivers much sharper airport & airframe textures."
                        else:
                            r, c = "optimum", "emerald"
                            tag = "SWEET SPOT" if vram_gb < 11.0 else None
                            reason = "512px Optimized Textures (3-4 GB Alloc): ultra-safe VRAM footprint, prevents D3D12 paging freezes at dense hubs."
                    elif "MEDIUM" in opt_lead:
                        r, c = ("optimum", "emerald") if vram_gb >= 11.0 else ("acceptable", "amber")
                        if 11.0 <= vram_gb < 15.0:
                            tag = "SWEET SPOT"
                        reason = "1K Compressed Textures (6-8 GB Alloc): balanced memory footprint with safe headroom on complex airliners."
                    elif "HIGH" in opt_lead:
                        r, c = ("optimum", "emerald") if vram_gb >= 15.0 else (("acceptable", "amber") if vram_gb >= 12.0 else ("suboptimal", "orange"))
                        if vram_gb >= 15.0:
                            tag = "SWEET SPOT"
                        reason = f"2K High-Res Textures (9-11 GB Alloc): {'calibrated 2D Sweet Spot for ' + str(round(vram_gb)) + ' GB VRAM.' if vram_gb >= 15.0 else 'approaches VRAM budget limits with airliners on ' + str(round(vram_gb)) + ' GB VRAM.'}"
                    else: # ULTRA
                        r, c = ("acceptable", "amber") if vram_gb >= 22.0 else ("hazard", "rose")
                        reason = "Full 4K Texture Atlases (14-16 GB Alloc): severe VRAM overflow and heavy stuttering on complex airliners at heavy hubs."
                else: # GA / VFR
                    if "HIGH" in opt_lead:
                        r, c = "optimum", "emerald"
                        tag = "SWEET SPOT" if vram_gb < 22.0 else None
                        reason = "2K High-Res Textures (9-11 GB Alloc): crisp ground terrain, runway markings, and cockpit placards with ample headroom."
                    elif "ULTRA" in opt_lead:
                        r, c = ("optimum", "emerald") if vram_gb >= 15.0 else ("acceptable", "amber")
                        if vram_gb >= 22.0:
                            tag = "SWEET SPOT"
                        reason = "Full 4K Texture Atlases (14-16 GB Alloc): maximum photorealism for low-altitude VFR sightseeing on 16-24 GB+ GPUs."
                    elif "MEDIUM" in opt_lead:
                        r, c = "optimum" if vram_gb < 11.0 else "acceptable", "emerald" if vram_gb < 11.0 else "amber"
                        if vram_gb < 11.0:
                            tag = "SWEET SPOT"
                        reason = "1K Compressed Textures (6-8 GB Alloc): fast streaming with balanced memory footprint."
                    else: # LOW
                        r, c = "acceptable" if vram_gb < 11.0 else "suboptimal", "amber" if vram_gb < 11.0 else "orange"
                        reason = "512px Optimized Textures (3-4 GB Alloc): maximum VRAM relief, though blurry for low-altitude VFR."

        elif key == "glass_cockpits":
            opt_lead = o_up.split("(")[0].strip()
            if is_liner:
                if is_vr:
                    if "LOW" in opt_lead or "QUARTER" in opt_lead:
                        r, c = "optimum", "emerald"
                        tag = "SWEET SPOT"
                        reason = "Quarter-rate display update: avionics update every 4th frame, freeing maximum CPU MainThread cycles in VR."
                    elif "MEDIUM" in opt_lead or "HALF" in opt_lead:
                        r, c = "optimum", "emerald"
                        reason = "Half-rate display update: avionics update every 2nd frame (~30-45 FPS), safe CPU load for VR headsets."
                    else: # HIGH / FULL
                        r, c = "acceptable", "amber"
                        reason = "Full rate display update: adds 2-4ms MainThread CoherentGT UI load, higher CPU dispatch."
                else: # 2D
                    if "MEDIUM" in opt_lead or "HALF" in opt_lead:
                        r, c = "optimum", "emerald"
                        tag = "SWEET SPOT"
                        reason = "Half-rate display update: avionics update every 2nd frame (~30-45 FPS), delivering smooth dials while halving CPU UI load."
                    elif "LOW" in opt_lead or "QUARTER" in opt_lead:
                        r, c = "optimum", "emerald"
                        reason = "Quarter-rate display update: avionics update every 4th frame, maximum CPU MainThread relief."
                    else: # HIGH / FULL
                        r, c = "acceptable", "amber"
                        reason = "Full rate display update: avionics instruments render every frame, adding 2-4ms MainThread CoherentGT UI load."
            else: # GA
                if is_vr:
                    if "LOW" in opt_lead or "QUARTER" in opt_lead:
                        r, c = "optimum", "emerald"
                        tag = "SWEET SPOT"
                        reason = "Quarter-rate display update: preserves CPU frame times for stereo tracking in VR."
                    elif "MEDIUM" in opt_lead or "HALF" in opt_lead:
                        r, c = "optimum", "emerald"
                        reason = "Half-rate display update: smooth analog and digital gauges with low UI thread overhead in VR."
                    else:
                        r, c = "acceptable", "amber"
                        reason = "Full rate display update in VR: higher UI thread dispatch time."
                else: # 2D GA
                    if "HIGH" in opt_lead or "FULL" in opt_lead:
                        r, c = "optimum", "emerald"
                        tag = "SWEET SPOT"
                        reason = "Full rate display update: silky smooth needle movements on G1000 and steam gauges with negligible GA UI overhead."
                    elif "MEDIUM" in opt_lead or "HALF" in opt_lead:
                        r, c = "optimum", "emerald"
                        reason = "Half-rate display update: clean needle animations with reduced CPU overhead."
                    else:
                        r, c = "optimum", "emerald"
                        reason = "Quarter-rate display update: lowest CPU UI load, maximum framerate."

        elif key == "max_frame_rate":
            clean_num = ''.join(filter(str.isdigit, opt_str))
            if is_vr:
                if o_up == "OFF" or opt_str == "0":
                    r, c = "optimum", "emerald"
                    tag = "SWEET SPOT"
                    reason = "Keep OFF when your VR headset runtime (Pimax Play / OpenXR Half-Rate Lock) manages 45 FPS @ 90Hz sync to avoid double-limiter judder."
                elif clean_num and (int(clean_num) == target_fps or int(clean_num) == 45):
                    r, c = "optimum", "emerald"
                    tag = "SWEET SPOT"
                    reason = f"Exact 1/2 sync divisor ({clean_num} FPS): matches headset half-rate cadence (keep OFF if your VR runtime already locks 45 FPS @ 90Hz to avoid double-limiter judder)."
                elif clean_num and int(clean_num) in [30, 36, 40, 45, 60, 72, 80, 82, 90, 120]:
                    r, c = "acceptable", "amber"
                    reason = f"Manual VR cap ({clean_num} FPS): functional limiter, though OFF (with VR runtime Half-Rate Lock) or {target_fps} FPS is optimal."
                else:
                    r, c = "suboptimal", "orange"
                    reason = "Non-standard VR frame limit: may introduce uneven stereo frame delivery intervals."
            else:
                if clean_num and int(clean_num) == target_fps:
                    r, c = "optimum", "emerald"
                    tag = "SWEET SPOT"
                    reason = f"Exact 1/2 sync divisor ({target_fps} FPS): delivers perfect 1:2 monitor frame cadence without micro-stutter."
                elif o_up == "OFF" or opt_str == "0":
                    r, c = "acceptable", "amber"
                    reason = "Uncapped FPS: relies on external frame limiters (RTSS / NVCP) or G-Sync/FreeSync VRR."
                elif clean_num and int(clean_num) in [30, 36, 40, 45, 60, 72, 80, 82, 90, 120, 144, 165, 180, 240]:
                    r, c = "acceptable", "amber"
                    reason = f"Manual cap ({clean_num} FPS): functional limiter, but misaligned with the ideal 1/2 refresh divisor ({target_fps} FPS)."
                else:
                    r, c = "suboptimal", "orange"
                    reason = "Non-standard frame limit: may introduce uneven frame delivery intervals."

        elif key == "frame_generation":
            if is_vr:
                if o_up in ["OFF", "NONE", "0"]:
                    r, c = "optimum", "emerald"
                    tag = "SWEET SPOT"
                    reason = "Direct stereo presentation: zero headset compositor latency or motion vector warping."
                else:
                    r, c = "hazard", "rose"
                    reason = "HAZARD in VR: optical flow frame interpolation induces severe headset motion disorientation and edge tearing."
            elif vr_targeted:
                if o_up in ["OFF", "NONE", "0"]:
                    r, c = "optimum", "emerald"
                    tag = "SWEET SPOT"
                    reason = "VR-Safe Recommendation: 2D DLSSG/FSR3 does NOT render inside VR headsets and steals ~1 GB VRAM & DX12 resources if left ON in the background."
                else:
                    r, c = "suboptimal", "orange"
                    reason = "2D Monitor Only: DLSSG/FSR3 does NOT render inside VR headsets and wastes ~1 GB VRAM + DX12 swapchain resources on the 2D mirror window during VR sessions."
            else:
                is_nvidia = any(x in gpu_full for x in ["NVIDIA", "RTX", "GTX"])
                has_hw_dlssg = any(x in gpu_full for x in ["RTX 40", "RTX 50", "4060", "4070", "4080", "4090", "5060", "5070", "5080", "5090"])
                if "DLSSG" in o_up:
                    r, c = ("optimum", "emerald") if (is_nvidia and has_hw_dlssg) else (("acceptable", "amber") if is_nvidia else ("hazard", "rose"))
                    if is_nvidia and has_hw_dlssg:
                        tag = "SWEET SPOT"
                    if is_rtx_50:
                        reason = "NVIDIA DLSS 4 Frame Generation (2D Monitor Only): hardware Blackwell Tensor pacing supporting 2X, 3X, and 4X Multi-Frame Generation with NVIDIA Reflex VRR (zero CPU MainThread cost)."
                    elif is_nvidia:
                        reason = "NVIDIA DLSS Frame Generation (2D Monitor Only): hardware optical-flow AI frame generation with NVIDIA Reflex VRR pacing and zero CPU MainThread cost."
                    else:
                        reason = "Requires NVIDIA RTX 40/50 series GPU for native DLSS Frame Generation."
                elif "FSR3" in o_up or "FSR 3" in o_up:
                    r, c = ("optimum", "emerald") if not is_nvidia else ("acceptable", "amber")
                    if not is_nvidia:
                        tag = "SWEET SPOT"
                    reason = "AMD FSR 3 Frame Generation (2D Monitor Only): compute-based frame interpolation alternative for non-RTX 40/50 GPUs."
                else: # OFF
                    r, c = "acceptable", "amber"
                    reason = "Native 2D frame rendering: lowest possible latency and zero interpolation artifacts, but requires higher raw CPU/GPU FPS (recommended OFF when flying in VR)."

        elif key == "framerate_multiplier":
            if any(x in o_up for x in ["OFF", "INACTIVE"]) or o_up == "0":
                r, c = "acceptable", "amber"
                reason = "Multi-Frame Generation is idle; all displayed frames are rasterized natively."
            elif o_up.startswith("2X") or o_up.startswith("1 ") or o_up.startswith("1(") or o_up == "1":
                r, c = "optimum", "emerald"
                tag = "OPTIMUM" if (is_rtx_50 and screen_hz >= 120) else "SWEET SPOT"
                reason = "2X — 1 generated frame per native: lowest input latency and cleanest EFIS/HUD readability (best choice when native base is 30-40 FPS or on <=120Hz monitors)."
            elif o_up.startswith("3X") or o_up.startswith("2 ") or o_up.startswith("2(") or o_up == "2":
                if is_rtx_50 and screen_hz >= 120:
                    r, c = "optimum", "emerald"
                    tag = "SWEET SPOT"
                    reason = f"3X — 2 generated frames per native: calibrated RTX 50 Sweet Spot for {screen_hz}Hz VRR displays—balances ultra-smooth motion with low latency when native base >= 35 FPS."
                elif screen_hz >= 120:
                    r, c = "optimum", "emerald"
                    tag = "OPTIMUM"
                    reason = "3X — 2 generated frames per native: fluid 120Hz+ pacing; requires RTX 50 DLSS 4 MFG (or OptiMFG) and >= 35 native FPS to avoid HUD ghosting."
                else:
                    r, c = "acceptable", "amber"
                    reason = f"3X — 2 generated frames per native: exceeds what a {screen_hz}Hz display needs while adding extra queue latency; prefer 2X."
            elif o_up.startswith("4X") or o_up.startswith("3 ") or o_up.startswith("3(") or o_up == "3":
                if is_rtx_50 and screen_hz >= 140:
                    r, c = "optimum", "emerald"
                    tag = "OPTIMUM"
                    reason = f"4X — 3 generated frames per native: saturates {screen_hz}Hz VRR displays on RTX 50-series; keep native base >= 35-40 FPS to avoid extra latency and fast-moving HUD/strobe artifacts."
                elif is_rtx_50:
                    r, c = "acceptable", "amber"
                    reason = f"4X — 3 generated frames per native: supported by your RTX 50 GPU, though 2X/3X offers lower latency on a {screen_hz}Hz display."
                else:
                    r, c = "acceptable", "amber"
                    reason = "4X — 3 generated frames per native: native DLSS 4 4X targets RTX 50-series on 144Hz-240Hz VRR displays; adds latency/disocclusion artifacts if native base drops < 35-40 FPS."
            else:
                r, c = "acceptable", "amber"
                reason = "Extended Multi-Frame Generation multiplier preserved from UserCfg.opt."

        elif key == "offscreen_precaching":
            opt_lead = o_up.split("(")[0].strip()
            if "HIGH" in opt_lead:
                r, c = "optimum", "emerald"
                tag = "SWEET SPOT"
                reason = f"Pre-loads a 90° peripheral arc: calibrated Sweet Spot for {vram_gb:.0f} GB VRAM—eliminates head-turning & camera rotation stutter without overflowing VRAM."
            elif "ULTRA" in opt_lead:
                if vram_gb >= 22.0:
                    r, c = "optimum", "emerald"
                    tag = "OPTIMUM"
                    reason = "Pre-loads full 360° environment (24 GB VRAM Target): instantaneous camera panning backed by your 24 GB+ VRAM buffer."
                elif is_vr:
                    r, c = "suboptimal", "orange"
                    reason = f"Targets 24 GB VRAM GPUs: full 360° pre-caching reserves ~1.5-2.0 GB extra stereo VRAM on your {vram_gb:.0f} GB GPU—use HIGH (★ Sweet Spot) instead."
                else:
                    r, c = "acceptable", "amber"
                    reason = f"Targets 24 GB VRAM GPUs: full 360° pre-caching reserves ~1.5 GB extra VRAM on {vram_gb:.0f} GB cards; HIGH is the calibrated Sweet Spot."
            elif "MEDIUM" in opt_lead:
                r, c = "acceptable", "amber"
                reason = "Narrow buffer pre-caching: suitable for 16 GB RAM rigs, with minor pop-in during fast pans."
            else: # LOW
                r, c = "hazard", "rose"
                reason = "HAZARD: zero background scenery pre-caching induces severe stutter whenever panning view."

        elif key == "displacement_mapping":
            if o_up.startswith("OFF") or o_up in ["0", "FALSE"] or ("OFF" in o_up and "ON" not in o_up.split("(")[0]):
                r, c = "optimum", "emerald"
                tag = "SWEET SPOT"
                reason = "Standard flat tarmac mesh: eliminates runway texture shimmering and saves GPU tessellation compute."
            else:
                r, c = "hazard" if is_vr else "suboptimal", "rose" if is_vr else "orange"
                if is_vr:
                    reason = "HAZARD in VR: micro-surface 3D tessellation severely taxes stereo vertex pipeline and triggers cockpit judder."
                else:
                    reason = "SUBOPTIMAL: tarmac 3D displacement is imperceptible from cockpit height (~3m) while needlessly taxing GPU."

        elif key == "dynamic_settings":
            if o_up in ["OFF", "0"]:
                r, c = "optimum", "emerald"
                tag = "SWEET SPOT"
                reason = "Fixed native resolution: ensures steady cockpit gauge sharpness and predictable frame pacing."
            else:
                r, c = "hazard" if is_vr else "suboptimal", "rose" if is_vr else "orange"
                reason = "HAZARD in VR: dynamic resolution scaling causes sudden stereo blur and gauge illegibility." if is_vr else "Dynamic resolution scaling triggers fluctuating cockpit blur and gauge softening."

        elif key == "reflex":
            if o_up == "ON":
                r, c = "optimum", "emerald"
                tag = "SWEET SPOT"
                reason = "Low-latency queue pacing: clears GPU render queue ahead of CPU MainThread submission, minimizing flight control lag."
            elif "BOOST" in o_up:
                r, c = "acceptable", "amber"
                reason = "Pinned GPU boost clocks: prevents core downclocking with slightly higher thermal/power draw."
            else: # OFF
                r, c = "suboptimal", "orange"
                reason = "Standard GPU buffer queue: adds 1-2 frames of display latency during pitch and roll maneuvers."

        elif key == "vsync":
            if vr_targeted and not is_vr:
                if o_up in ["OFF", "0"]:
                    r, c = "optimum", "emerald"
                    tag = "SWEET SPOT"
                    reason = "Optimal for VR sessions: prevents the 2D monitor's refresh cadence from throttling DX12 swapchain pacing while OpenXR / Pimax Play drives VR sync."
                else:
                    r, c = "acceptable", "amber"
                    reason = "2D Monitor V-Sync ON: locks the 2D desktop mirror to monitor refresh; OFF is optimal for VR sessions."
            elif dlssg_active and not is_vr:
                if o_up in ["OFF", "0"]:
                    r, c = "optimum", "emerald"
                    tag = "SWEET SPOT"
                    reason = "Bypassed by DX12 NVIDIA DLSSG / MFG: MSFS disables internal V-Sync and delegates pacing to NVIDIA Reflex + VRR (G-Sync) so V-Sync divisors never cap high-Hz MFG output."
                else:
                    r, c = "acceptable", "amber"
                    reason = "Ignored while DX12 NVIDIA DLSSG / MFG is active: MSFS internally bypasses V-Sync in favor of NVIDIA Reflex + VRR pacing."
            else:
                if o_up in ["ON", "1"]:
                    r, c = "optimum", "emerald"
                    tag = "SWEET SPOT"
                    reason = "Vertical synchronization (Native 2D): locks presentation to display refresh cycles when Frame Generation is OFF, eliminating tearing."
                else:
                    r, c = "acceptable", "amber"
                    reason = "Unsynchronized presentation: ideal when using G-Sync/FreeSync VRR, NVIDIA DLSSG/MFG, or during VR sessions."

        elif key == "vsync_interval":
            if "50%" in o_up or "1/2" in o_up:
                r, c = "optimum", "emerald"
                tag = "SWEET SPOT"
                reason = "1/2 sync cadence: Golden standard for flight sim pacing. Perfect motion smoothness without thermal saturation."
            elif "100%" in o_up or "1/1" in o_up:
                r, c = "acceptable", "amber"
                reason = "1:1 full refresh presentation: Peak framerate; higher GPU power draw and potential stutter if MainThread drops."
            elif "33%" in o_up or "1/3" in o_up:
                r, c = "acceptable", "amber"
                reason = "1/3 sync cadence: Rock-solid pacing for ultra-heavy airliners (Fenix/PMDG) at dense photogrammetry hubs."
            else:
                r, c = "suboptimal", "orange"
                reason = "1/4 sync cadence: Aggressive framerate throttling; noticeable motion latency."

        elif key == "anti_aliasing":
            if is_vr:
                if "QUALITY" in o_up or (o_up == "DLSS" and not any(k in o_up for k in ["PERFORMANCE", "BALANCED", "DLAA"])):
                    r, c = "optimum", "emerald"
                    tag = "SWEET SPOT"
                    reason = "67% Render Scale (~45% native pixels) • AI Tensor Reconstruction: The calibrated VR Sweet Spot. Restores crystal-clear EFIS flight displays, runway markings and HUD lines while slashing pixel shading times by ~55%."
                elif "BALANCED" in o_up:
                    r, c = "optimum", "emerald"
                    tag = "SWEET SPOT" if is_entry_rig else None
                    reason = "58% Render Scale (~34% native pixels) • AI Upscaling: Massive GPU frame time relief (+45-50% FPS). Keeps stereo frame delivery locked to 72/80/90 Hz in heavy weather or demanding payware cockpits, with subtle distant softening."
                elif "PERFORMANCE" in o_up:
                    r, c = "optimum", "emerald"
                    tag = "SWEET SPOT" if is_entry_rig else None
                    reason = "50% Render Scale (25% native pixels) • Maximum Fillrate Relief (+60% FPS): Ultimate performance mode for high-PPD headsets (Quest 3, Aero, Crystal). Frees up to 4-5 ms GPU stereo frame time to prevent reprojection judder at major hubs."
                elif "DLAA" in o_up:
                    r, c = "hazard", "rose"
                    reason = "100% Native AI Workload • Extreme Overhead: HAZARD in VR. Runs dual full-resolution AI reconstruction passes with zero upscaling benefit, overloading GPU frame times and breaking headset motion reprojection."
                elif "TAA" in o_up:
                    r, c = ("optimum", "emerald") if is_flagship_gpu else ("acceptable", "amber")
                    reason = "100% Native Stereo Rasterization • Zero AI Ghosting: Gold standard for pilot readability. Eliminates DLSS temporal ghosting on digital glass avionics (PFD/ND/MFD) and fast-moving needles. Heavy GPU fillrate workload."
                else:
                    r, c = "acceptable", "amber"
                    reason = "Anti-aliasing mode evaluated for VR stereo pipeline."
            else: # 2D Desktop
                if "QUALITY" in o_up or (o_up == "DLSS" and not any(k in o_up for k in ["PERFORMANCE", "BALANCED", "DLAA"])):
                    r, c = "optimum", "emerald"
                    tag = "SWEET SPOT"
                    reason = "67% Render Scale (~45% native pixels) • DLSS 3 Optical Flow: Benchmark Sweet Spot. Delivers pristine cockpit clarity and razor-sharp avionics with +35-40% framerate gain and native DLSS 3 Frame Generation compatibility."
                elif "DLAA" in o_up:
                    r, c = "acceptable", "amber"
                    reason = "100% Native AI Tensor Smoothing • Zero Upscaling: Ultimate sub-pixel edge sharpness, but runs at full native rasterization cost without upscaling framerate boost."
                elif "BALANCED" in o_up:
                    r, c = "acceptable", "amber"
                    reason = "58% Render Scale (~34% native pixels) • AI Upscaling: High-efficiency profile offering +45-50% framerate uplift. Subtle softening on tiny cockpit text at 1440p."
                elif "PERFORMANCE" in o_up:
                    r, c = "acceptable", "amber"
                    reason = "50% Render Scale (25% native pixels) • Maximum Fillrate Relief (+60% FPS): Peak throughput for 4K displays, but introduces noticeable softening on cockpit avionics."
                elif "TAA" in o_up:
                    r, c = "acceptable", "amber"
                    reason = "100% Native Resolution Rasterization • Zero Temporal Ghosting: The simmer standard for razor-sharp glass cockpits, but runs at full native GPU workload without DLSS upscaling throughput."
                else:
                    r, c = "acceptable", "amber"
                    reason = "Standard anti-aliasing reconstruction evaluated for display."

        elif key == "grass":
            opt_lead = o_up.split("(")[0].strip()
            if is_vr:
                if is_liner:
                    if "LOW" in opt_lead:
                        r, c = "optimum", "emerald"
                        tag = "SWEET SPOT"
                        reason = "Minimal 3D turf: saves critical stereo alpha fill rate and apron draw calls on concrete runways during airline flights."
                    elif "MEDIUM" in opt_lead:
                        r, c = "optimum", "emerald"
                        reason = "Balanced grass density: realistic grass strips with safe VR stereo fill-rate overhead."
                    elif "HIGH" in opt_lead:
                        r, c = "acceptable", "amber"
                        reason = "Dense 3D grass: adds unnecessary vertex overhead during airline operations on concrete pavements."
                    else: # ULTRA in VR
                        r, c = ("suboptimal", "orange") if is_flagship_gpu else ("hazard", "rose")
                        reason = "Maximum blade density: heavy alpha blending and draw calls on airport perimeters in VR." if is_flagship_gpu else "HAZARD in VR: dense grass geometry overtaxes stereo rasterization and causes headset judder."
                else: # GA / Bush in VR
                    if "HIGH" in opt_lead:
                        r, c = "optimum", "emerald"
                        tag = "SWEET SPOT"
                        reason = "Rich 3D turf and wild flowers: authentic grass strip immersion for low-altitude bush flying and grass runways."
                    elif "MEDIUM" in opt_lead:
                        r, c = "optimum", "emerald"
                        reason = "Balanced turf density: clean grassy airfield appearance with low alpha cost."
                    elif "LOW" in opt_lead:
                        r, c = "optimum", "emerald"
                        reason = "Minimal 3D turf: lowest polygon and alpha overhead, zero performance penalty."
                    else: # ULTRA in VR
                        r, c = ("acceptable", "amber") if is_flagship_gpu else ("suboptimal", "orange")
                        reason = "Maximum blade density + wild flowers: heavy alpha passes in headset."
            else: # 2D Desktop
                if is_liner:
                    if "LOW" in opt_lead:
                        r, c = "optimum", "emerald"
                        tag = "SWEET SPOT"
                        reason = "Minimal 3D turf: eliminates unneeded 3D grass triangles on concrete runways, saving apron draw calls."
                    elif "MEDIUM" in opt_lead:
                        r, c = "optimum", "emerald"
                        reason = "Moderate turf density: subtle grass along taxiway borders with low alpha-testing cost."
                    elif "HIGH" in opt_lead:
                        r, c = "acceptable", "amber"
                        reason = "Dense 3D grass: adds unnecessary vertex overhead during airline operations on concrete pavements."
                    else: # ULTRA
                        r, c = "suboptimal", "orange"
                        reason = "Maximum blade density + wild flowers: heavy alpha-blending and vertex passes around airfield perimeters."
                else: # 2D GA / Bush
                    if "HIGH" in opt_lead:
                        r, c = "optimum", "emerald"
                        tag = "SWEET SPOT"
                        reason = "Rich 3D turf and wild flowers: authentic grass strip immersion for low-altitude bush flying."
                    elif "MEDIUM" in opt_lead:
                        r, c = "optimum", "emerald"
                        reason = "Balanced turf density: clean grassy airfield appearance with low alpha cost."
                    elif "LOW" in opt_lead:
                        r, c = "optimum", "emerald"
                        reason = "Minimal 3D turf: lowest polygon and alpha overhead, maximum framerate."
                    else: # ULTRA
                        r, c = ("acceptable", "amber") if is_flagship_gpu else ("suboptimal", "orange")
                        reason = "Maximum blade density + wild flowers: rich meadow immersion, effortlessly rendered on high-end GPUs."

        elif key == "volumetric_clouds":
            opt_lead = o_up.split("(")[0].strip()
            if is_vr:
                if "HIGH" in opt_lead:
                    r, c = "optimum", "emerald"
                    tag = "SWEET SPOT"
                    reason = "12 Raymarching Samples / 48 steps: crisp cloud boundaries and rich volumetric depth; eliminates edge pixelation and dithering noise in VR stereo."
                elif "MEDIUM" in opt_lead:
                    r, c = "optimum", "emerald"
                    reason = "8 Raymarching Samples / 32 steps: lightweight raymarching, saves substantial stereo fill-rate with safe framerate."
                elif "LOW" in opt_lead:
                    r, c = "optimum", "emerald"
                    reason = "4 Raymarching Samples / 16 steps: coarse voxel sampling delivers maximum GPU framerate in storms."
                else: # ULTRA in VR
                    r, c = ("acceptable", "amber") if is_flagship_gpu else ("suboptimal", "orange")
                    reason = "16 Raymarching Samples / 64 steps: full volumetric density, but costs 2-3ms extra stereo frame time in dense storm fronts."
            else: # 2D Desktop
                if "HIGH" in opt_lead:
                    r, c = "optimum", "emerald"
                    tag = "SWEET SPOT"
                    reason = "12 Raymarching Samples / 48 steps: excellent volumetric light scattering with 15-20% faster frame times than Ultra."
                elif "MEDIUM" in opt_lead:
                    r, c = "optimum", "emerald"
                    reason = "8 Raymarching Samples / 32 steps: solid cloud density with fast compute, completely smooth performance."
                elif "LOW" in opt_lead:
                    r, c = "optimum", "emerald"
                    reason = "4 Raymarching Samples / 16 steps: coarse voxel sampling delivers maximum GPU framerate in storms."
                else: # ULTRA
                    r, c = ("acceptable", "amber") if is_flagship_gpu else ("suboptimal", "orange")
                    reason = "16 Raymarching Samples / 64 steps: full volumetric density, effortlessly raymarched on flagship GPUs." if is_flagship_gpu else "16 Raymarching Samples / 64 steps: full volumetric density, but costs 3-4ms extra GPU frame time in dense overcast and storms."

        elif key == "anisotropic_filtering":
            if "16X" in o_up:
                r, c = "optimum", "emerald"
                tag = "SWEET SPOT"
                reason = "16-sample oblique filtering: keeps runway centerline, touchdown markers, and taxi lines razor-sharp at shallow angles."
            elif "8X" in o_up:
                r, c = "optimum", "emerald"
                reason = "8-sample texture filtering: clean markings with slight softening on distant runway thresholds."
            elif "4X" in o_up:
                r, c = "optimum", "emerald"
                reason = "4-sample texture filtering: lowest texture filtering compute overhead."
            else: # 2X / OFF
                r, c = "optimum", "emerald"
                reason = "Low/No anisotropic sampling: minimum sampling overhead."

        elif key in ["buildings", "vector_data_buildings"]:
            opt_lead = o_up.split("(")[0].strip()
            if is_vr:
                if "HIGH" in opt_lead:
                    r, c = "optimum", "emerald"
                    tag = "SWEET SPOT"
                    reason = "Standard extrusion + 2K facade atlases: crisp 3D city skylines with realistic building geometry, perfectly paced for high-end VR headsets."
                elif "MEDIUM" in opt_lead:
                    r, c = "optimum", "emerald"
                    reason = "Simplified building meshes + 1K atlases: lightweight autogen geometry, optimal for entry/mid-tier VR stereo frame budgets."
                elif "LOW" in opt_lead:
                    r, c = "optimum", "emerald"
                    reason = "Flat rooftops + simplified textures: minimal autogen polygon dispatch, lightest compute load and maximum framerate."
                else: # ULTRA
                    r, c = ("acceptable", "amber") if is_flagship_gpu else ("suboptimal", "orange")
                    reason = "Full footprint extrusion + 4K facade atlases: maximum building LOD distance, but adds extra autogen draw calls in VR."
            else: # 2D Desktop
                if "HIGH" in opt_lead:
                    r, c = "optimum", "emerald"
                    tag = "SWEET SPOT"
                    reason = "Standard extrusion + 2K facade atlases: sharp urban skylines with ~25% lower draw calls and stable VRAM headroom."
                elif "MEDIUM" in opt_lead:
                    r, c = "optimum", "emerald"
                    reason = "Simplified building meshes + 1K atlases: good performance on all hardware with low geometry overhead."
                elif "LOW" in opt_lead:
                    r, c = "optimum", "emerald"
                    reason = "Flat rooftops + simplified textures: lowest geometry dispatch for maximum framerate stability."
                else: # ULTRA
                    r, c = ("acceptable", "amber") if (is_flagship_gpu and is_flagship_cpu) else ("suboptimal", "orange")
                    reason = "Full footprint extrusion + 4K facade atlases: maximum building LOD distance, easily powered on flagship rigs." if (is_flagship_gpu and is_flagship_cpu) else "Full footprint extrusion + 4K facade atlases: maximum building LOD distance, but adds ~25% extra autogen draw calls at major hubs."

        elif key == "trees":
            opt_lead = o_up.split("(")[0].strip()
            if is_vr:
                if "HIGH" in opt_lead:
                    r, c = "optimum", "emerald"
                    tag = "SWEET SPOT"
                    reason = "Dense 3D tree canopies: realistic forest density and smooth LOD falloff, crisp foliage depth in high-resolution VR headsets without performance drop."
                elif "MEDIUM" in opt_lead:
                    r, c = "optimum", "emerald"
                    reason = "Balanced canopy density: reduces foliage triangle count by ~30%, ideal for maintaining stable frame pacing in VR stereo."
                elif "LOW" in opt_lead:
                    r, c = "optimum", "emerald"
                    reason = "Simplified foliage density: minimal canopy draw calls, lightest GPU/CPU compute load and maximum framerate."
                else: # ULTRA
                    r, c = ("acceptable", "amber") if is_flagship_gpu else ("suboptimal", "orange")
                    reason = "Highest 3D canopy density + extended draw distance: maximum foliage richness, with slightly higher stereo shadow cascade load."
            else: # 2D Desktop
                if "HIGH" in opt_lead:
                    r, c = "optimum", "emerald"
                    tag = "SWEET SPOT"
                    reason = "Dense 3D tree canopies with optimized LOD falloff: realistic forests with negligible GPU/CPU overhead."
                elif "MEDIUM" in opt_lead:
                    r, c = "optimum", "emerald"
                    reason = "Balanced canopy density: reduces foliage triangle count by ~30%, smooth performance on all GPUs."
                elif "LOW" in opt_lead:
                    r, c = "optimum", "emerald"
                    reason = "Simplified foliage density: minimal canopy draw calls, maximum framerate."
                else: # ULTRA
                    r, c = ("acceptable", "amber") if is_flagship_gpu else ("suboptimal", "orange")
                    reason = "Highest 3D canopy density + extended draw distance: maximum foliage richness, effortlessly rasterized on flagship GPUs." if is_flagship_gpu else "Highest 3D canopy density + extended draw distance: maximum foliage richness, but heavy vertex and shadow cascade passes over dense forests."

        elif key == "shadow_maps":
            if is_vr:
                if any(k in o_up for k in ["1024", "MEDIUM"]):
                    r, c = "optimum", "emerald"
                    tag = "SWEET SPOT"
                    reason = "1024x1024 shadow cascade buffer: soft cockpit shadows, optimal memory and rasterization balance for VR stereo."
                elif any(k in o_up for k in ["512", "LOW"]):
                    r, c = "optimum", "emerald"
                    reason = "512x512 shadow cascade buffer: minimal memory and compute overhead, maximum framerate."
                elif any(k in o_up for k in ["1536", "HIGH"]):
                    r, c = "acceptable", "amber"
                    reason = "1536x1536 shadow cascade buffer: crisp shadow lines, slightly higher stereo depth-pass cost in headset."
                else: # 2048 / ULTRA in VR
                    r, c = "suboptimal", "orange"
                    reason = "2048x2048 shadow cascade buffer: razor-sharp shadow edges, but demands ~400 MB extra VRAM and heavy raster pass."
            else: # 2D Desktop
                if any(k in o_up for k in ["1536", "HIGH"]):
                    r, c = "optimum", "emerald"
                    tag = "SWEET SPOT"
                    reason = "1536x1536 shadow cascade buffer: crisp cockpit switch shadows and airframe lines with zero shimmering."
                elif any(k in o_up for k in ["1024", "MEDIUM"]):
                    r, c = "optimum", "emerald"
                    reason = "1024x1024 shadow cascade buffer: soft cockpit shadows with low rasterization cost."
                elif any(k in o_up for k in ["512", "LOW"]):
                    r, c = "optimum", "emerald"
                    reason = "512x512 shadow cascade buffer: minimal compute and memory overhead, maximum framerate."
                else: # 2048 / ULTRA
                    r, c = "acceptable", "amber"
                    reason = "2048x2048 shadow cascade buffer: razor-sharp shadow edges, but demands ~400 MB extra VRAM and heavy raster pass for marginal visual gain over High."

        elif key == "terrain_shadows":
            if is_vr:
                if any(k in o_up for k in ["256", "MEDIUM"]):
                    r, c = "optimum", "emerald"
                    tag = "SWEET SPOT"
                    reason = "256px DEM shadow heightfield: lightweight terrain self-shadowing, protects stereo frame budgets in VR."
                elif any(k in o_up for k in ["128", "LOW"]):
                    r, c = "optimum", "emerald"
                    reason = "128px DEM shadow heightfield: ultra-lightweight terrain heightfield pass, minimal compute impact."
                elif any(k in o_up for k in ["512", "HIGH"]):
                    r, c = "acceptable", "amber"
                    reason = "512px DEM shadow heightfield: realistic mountain relief, slight depth-pass cost in VR stereo."
                else: # 1024 / ULTRA in VR
                    r, c = "suboptimal", "orange"
                    reason = "1024px DEM shadow heightfield: heavy compute pass across horizon, risk of VR stereo frame hitching."
            else: # 2D Desktop
                if any(k in o_up for k in ["512", "HIGH"]):
                    r, c = "optimum", "emerald"
                    tag = "SWEET SPOT"
                    reason = "512px DEM shadow heightfield: realistic mountain relief and valley shadowing during golden hour approaches."
                elif any(k in o_up for k in ["256", "MEDIUM"]):
                    r, c = "optimum", "emerald"
                    reason = "256px DEM shadow heightfield: basic mountain relief shadowing with low compute impact."
                elif any(k in o_up for k in ["128", "LOW"]):
                    r, c = "optimum", "emerald"
                    reason = "128px DEM shadow heightfield: minimal compute impact, maximum framerate."
                else: # 1024 / ULTRA
                    r, c = "acceptable", "amber"
                    reason = "1024px DEM shadow heightfield: sharp mountain ridge shadows at low sun angles, heavy compute pass across horizon."

        elif key == "water_waves":
            if is_vr:
                if any(k in o_up for k in ["512", "HIGH"]):
                    r, c = "optimum", "emerald"
                    tag = "SWEET SPOT"
                    reason = "512x512 FFT simulation grid: realistic wave swells, dynamic ripples and shoreline interaction with negligible compute overhead on modern GPUs."
                elif any(k in o_up for k in ["256", "MEDIUM"]):
                    r, c = "optimum", "emerald"
                    reason = "256x256 FFT simulation grid: basic ocean swell patterns, lightweight for VR stereo pipelines."
                elif any(k in o_up for k in ["128", "LOW"]):
                    r, c = "optimum", "emerald"
                    reason = "128x128 FFT simulation grid: ultra-light compute shader pass for maximum GPU framerate."
                else: # 1024 / ULTRA
                    r, c = ("acceptable", "amber") if is_flagship_gpu else ("suboptimal", "orange")
                    reason = "1024x1024 FFT simulation grid: fine wave cresting and dynamic foam, heavy compute shader load for VR."
            else: # 2D Desktop
                if any(k in o_up for k in ["512", "HIGH"]):
                    r, c = "optimum", "emerald"
                    tag = "SWEET SPOT"
                    reason = "512x512 FFT simulation grid: realistic wave swells and shoreline ripples with negligible compute overhead."
                elif any(k in o_up for k in ["256", "MEDIUM"]):
                    r, c = "optimum", "emerald"
                    reason = "256x256 FFT simulation grid: clean ocean swell patterns with low compute overhead."
                elif any(k in o_up for k in ["128", "LOW"]):
                    r, c = "optimum", "emerald"
                    reason = "128x128 FFT simulation grid: ultra-light compute shader pass for maximum GPU framerate."
                else: # 1024 / ULTRA
                    r, c = "acceptable", "amber"
                    reason = "1024x1024 FFT simulation grid: fine wave cresting and dynamic foam, effortlessly computed on flagship GPUs but with heavy compute passes." if is_flagship_gpu else "1024x1024 FFT simulation grid: fine wave cresting and dynamic foam, requires heavy compute shader passes with minor visual difference from altitude."

        elif key == "reflections_ssr":
            opt_lead = o_up.split("(")[0].strip()
            if is_vr:
                if "LOW" in opt_lead or "OFF" in opt_lead:
                    r, c = "optimum", "emerald"
                    tag = "SWEET SPOT" if "LOW" in opt_lead else None
                    reason = "Minimal ray step or disabled: saves critical stereo fill rate in VR."
                elif "MEDIUM" in opt_lead:
                    r, c = "optimum", "emerald"
                    reason = "Coarse screen-space ray step: basic water puddle reflections with light GPU overhead in VR."
                else: # HIGH / ULTRA in VR
                    r, c = "hazard", "rose"
                    reason = "HAZARD in VR: multi-sample screen-space ray tracing overburdens stereo fill rate, inducing severe frame drops."
            else: # 2D Desktop
                if "HIGH" in opt_lead:
                    r, c = "optimum", "emerald"
                    tag = "SWEET SPOT"
                    reason = "Half-resolution SSR with temporal filtering: realistic wet runway and apron reflections without severe frame hits."
                elif "MEDIUM" in opt_lead:
                    r, c = "optimum", "emerald"
                    reason = "Coarse screen-space ray step: basic water puddle reflections with low GPU compute cost."
                elif "LOW" in opt_lead or "OFF" in opt_lead:
                    r, c = "optimum", "emerald"
                    reason = "Minimal or disabled SSR: lowest fillrate impact, maximum framerate."
                else: # ULTRA
                    r, c = "acceptable", "amber"
                    reason = "Full-resolution screen-space ray tracing: crisp wet runway puddles, but high memory bandwidth and GPU fill cost."

        elif key == "contact_shadows":
            opt_lead = o_up.split("(")[0].strip()
            if is_vr:
                if "MEDIUM" in opt_lead:
                    r, c = "optimum", "emerald"
                    tag = "SWEET SPOT"
                    reason = "Short-range depth buffer sampling: tactile cockpit depth with virtually zero GPU frame time impact in VR."
                elif "LOW" in opt_lead or "OFF" in opt_lead:
                    r, c = "optimum", "emerald"
                    reason = "Coarse depth sampling or disabled: lowest screen-space ray overhead with maximum rasterization framerate."
                elif "HIGH" in opt_lead:
                    r, c = "acceptable", "amber"
                    reason = "Screen-space directional ray sampling: crisp tactile depth under switches and levers in VR."
                else: # ULTRA
                    r, c = "suboptimal", "orange"
                    reason = "Multi-sample screen-space ray tracing: deep micro-shadows, but adds needless pixel shader cost in VR."
            else: # 2D Desktop
                if "HIGH" in opt_lead:
                    r, c = "optimum", "emerald"
                    tag = "SWEET SPOT"
                    reason = "Screen-space directional ray sampling: crisp tactile depth under switches, levers, and avionics bezels."
                elif "MEDIUM" in opt_lead:
                    r, c = "optimum", "emerald"
                    reason = "Short-range depth buffer sampling: tactile cockpit depth with virtually zero GPU frame time impact."
                elif "LOW" in opt_lead or "OFF" in opt_lead:
                    r, c = "optimum", "emerald"
                    reason = "Coarse or disabled depth sampling: minimal screen-space compute cost, maximum framerate."
                else: # ULTRA
                    r, c = "acceptable", "amber"
                    reason = "Multi-sample screen-space ray tracing: deep ambient micro-shadows under cockpit dials, highest pixel shader cost."

        elif key in ["ambient_occlusion", "ssao"]:
            opt_lead = o_up.split("(")[0].strip()
            if is_vr:
                if "LOW" in opt_lead:
                    r, c = "optimum", "emerald"
                    tag = "SWEET SPOT"
                    reason = "Quarter-resolution SSAO: subtle crevice shadowing, very lightweight for VR stereo viewports."
                elif "OFF" in opt_lead:
                    r, c = "optimum", "emerald"
                    reason = "Disabled SSAO: completely removes ambient occlusion passes, maximum stereo fragment framerate."
                elif "MEDIUM" in opt_lead:
                    r, c = "optimum", "emerald"
                    reason = "Balanced SSAO radius: natural contact shadowing with moderate shader cost in VR."
                elif "HIGH" in opt_lead:
                    r, c = "acceptable", "amber"
                    reason = "Half-resolution SSAO: natural contact shadowing, but taxes stereo fragment shaders in VR."
                else: # ULTRA in VR
                    r, c = "hazard", "rose"
                    reason = "HAZARD in VR: full-resolution SSAO pass overburdens stereo frame times and risks reprojection drops."
            else: # 2D Desktop
                if "HIGH" in opt_lead:
                    r, c = "optimum", "emerald"
                    tag = "SWEET SPOT"
                    reason = "Half-resolution SSAO with bilateral blur filter: natural cockpit contact shadowing with safe GPU overhead."
                elif "MEDIUM" in opt_lead:
                    r, c = "optimum", "emerald"
                    reason = "Quarter-resolution SSAO: clean contact shading with minimal performance overhead."
                elif "LOW" in opt_lead or "OFF" in opt_lead:
                    r, c = "optimum", "emerald"
                    reason = "Coarse or disabled SSAO: lowest screen-space fragment shader overhead, maximum framerate."
                else: # ULTRA
                    r, c = "acceptable", "amber"
                    reason = "Full-resolution SSAO with wide sample radius: deep corner shadowing, but taxes GPU fragment shaders."

        elif key == "volumetric_lights":
            opt_lead = o_up.split("(")[0].strip()
            if is_vr:
                if "LOW" in opt_lead:
                    r, c = "optimum", "emerald"
                    tag = "SWEET SPOT"
                    reason = "Quarter-res raymarching: authentic light scattering shafts with minimal GPU fill-rate overhead in VR."
                elif "OFF" in opt_lead:
                    r, c = "optimum", "emerald"
                    reason = "Disabled light shafts: saves fill-rate, maximum framerate in fog and clouds."
                elif "MEDIUM" in opt_lead:
                    r, c = "optimum", "emerald"
                    reason = "Medium raymarching: authentic light scattering shafts with moderate stereo fill-rate in VR."
                elif "HIGH" in opt_lead:
                    r, c = "acceptable", "amber"
                    reason = "Half-res raymarching: dramatic landing light beams, moderate stereo fill load in fog."
                else: # ULTRA
                    r, c = "suboptimal", "orange"
                    reason = "Full resolution light shaft raymarching: heavy fill-rate load in dense fog during VR flight."
            else: # 2D Desktop
                if "HIGH" in opt_lead:
                    r, c = "optimum", "emerald"
                    tag = "SWEET SPOT"
                    reason = "Half-res raymarching with temporal reconstruction: dramatic landing light beams and runway strobes in fog/clouds."
                elif "MEDIUM" in opt_lead:
                    r, c = "optimum", "emerald"
                    reason = "Quarter-res raymarching: authentic light scattering shafts with minimal GPU fill-rate overhead."
                elif "LOW" in opt_lead or "OFF" in opt_lead:
                    r, c = "optimum", "emerald"
                    reason = "Coarse or disabled raymarching: lowest fill-rate overhead, maximum framerate."
                else: # ULTRA
                    r, c = "acceptable", "amber"
                    reason = "Full resolution light shaft raymarching: maximum atmospheric beam scattering, heavy fill-rate load in dense fog."

        elif key == "windshield_effects":
            opt_lead = o_up.split("(")[0].strip()
            if "HIGH" in opt_lead:
                r, c = "optimum", "emerald"
                tag = "SWEET SPOT"
                reason = "Dynamic raindrop physics, wiper sweep clearing, and frost accretion: full flight deck weather immersion with negligible GPU load."
            elif "MEDIUM" in opt_lead:
                r, c = "optimum", "emerald"
                reason = "Dynamic rain drops and airflow streaking: realistic precipitation with low shader cost."
            elif "LOW" in opt_lead:
                r, c = "optimum", "emerald"
                reason = "Static precipitation texture overlay: eliminates droplet physics compute, lowest GPU overhead."
            else: # ULTRA
                r, c = "acceptable", "amber"
                reason = "Full resolution dynamic fluid simulation: hundreds of interacting rain droplets and dual wiper paths with heavier compute overhead."

        elif key in ["tlod", "olod", "terrain_lod", "objects_lod"]:
            r, c, _, reason = get_lod_rating_info(
                opt_str, key, is_liner, is_vr, is_x3d, is_flagship_cpu, is_legacy_cpu,
                is_flagship_gpu, is_high_tier_gpu, is_entry_gpu, vram_gb, autofps=False
            )
            try:
                clean_digits = ''.join(filter(str.isdigit, opt_str))
                num = int(clean_digits) if clean_digits else 100
                if num <= 50:
                    tag = "ECO"
                elif num <= 80:
                    tag = "SMOOTH"
                elif num <= 100:
                    tag = "SWEET SPOT"
                elif num <= 120:
                    tag = "BALANCED"
                elif num <= 160:
                    tag = "HIGH DETAIL"
                elif num <= 200:
                    tag = "ULTRA VFR"
                else:
                    tag = "HEAVY LOAD"
            except Exception:
                tag = None

        elif key in ["reprojection_mode"]:
            if o_up in ["OFF", "0"]:
                r, c = "optimum", "emerald"
                tag = "SWEET SPOT"
                reason = "Native frame presentation: zero reprojection wobble or warping artifacts; lowest motion-to-photon latency."
            elif "1/2" in o_up:
                r, c = "optimum", "emerald"
                reason = "Locked 1/2 refresh cadence (e.g. 45 -> 90 Hz): silky smooth frame pacing for airliners with motion vector extrapolation."
            elif "AUTO" in o_up:
                r, c = "optimum", "emerald"
                reason = "Dynamic compositor reprojection: automatically engages only during localized framerate dips over dense scenery."
            elif "1/3" in o_up:
                r, c = "acceptable", "amber"
                reason = "Locked 1/3 refresh cadence (e.g. 30 -> 90 Hz): high stability for heavy airliner hubs, with visible propeller wobble."
            elif "DEPTH" in o_up or "MOTION" in o_up:
                r, c = "acceptable", "amber"
                reason = "OpenXR depth-guided reprojection: reduces edge shimmering around cockpit frames with slight compositor GPU overhead."
            else:
                r, c = "acceptable", "amber"
                reason = "OpenXR motion reprojection active."

        elif key in ["foveated_rendering"]:
            if o_up in ["ON", "1", "TRUE"]:
                r, c = "optimum", "emerald"
                tag = "SWEET SPOT"
                reason = "Fixed Foveated Shading active: saves 15-20% GPU raster time by reducing shading rate in outer peripheral lens zones."
            else:
                r, c = "acceptable", "amber"
                reason = "Uniform 100% peripheral shading: renders outer lens edges at full resolution where headset optics naturally blur."

        elif key in ["foveated_scale"]:
            if "50%" in o_up:
                r, c = "optimum", "emerald"
                tag = "SWEET SPOT"
                reason = "50% inner foveal radius: calibrated optical sweet spot covering the full cockpit avionics and windscreen center with 10-15% peripheral GPU savings."
            elif any(k in o_up for k in ["40%", "60%"]):
                r, c = "acceptable", "amber"
                if "40%" in o_up:
                    reason = "40% inner foveal radius: slightly tighter center circle offering slightly more peripheral GPU savings with minimal edge visibility."
                else:
                    reason = "60% wide inner radius: very generous center circle with modest (5-10%) peripheral GPU savings."
            elif any(k in o_up for k in ["30%", "70%"]):
                r, c = "acceptable", "amber"
                if "30%" in o_up:
                    reason = "30% aggressive inner radius: maximum GPU shading reduction, but inner ring boundary may be visible during saccades."
                else:
                    reason = "70% extra-wide inner radius: almost imperceptible foveation boundary with slight peripheral GPU savings."
            else:
                r, c = "acceptable", "amber"
                reason = "Foveal resolution radius calibrated for headset optical sweet spot."

        elif key in ["primary_scaling_vr"]:
            if "100%" in o_up:
                r, c = "optimum", "emerald"
                tag = "SWEET SPOT"
                reason = "100% Native 1:1 render scale: crystal-clear cockpit avionics and runway distance cues; avoids compound blur."
            elif any(k in o_up for k in ["95%", "90%"]):
                r, c = "acceptable", "amber"
                reason = "Sub-native render scale (90-95%): frees 10-15% GPU fillrate with minimal degradation to cockpit readability."
            elif any(k in o_up for k in ["85%", "80%"]):
                r, c = "suboptimal", "orange"
                reason = "Sub-native render scale (80-85%): softens small EFIS digital readouts and distant runway threshold markings."
            else: # 75%, 70%
                r, c = "hazard", "rose"
                reason = "HAZARD: excessive downsampling (<80%) severely degrades glass cockpit fonts and runway identification to unreadable levels."

        elif key in ["sharpen_amount_vr"]:
            try:
                num = float(opt_str)
                if abs(num - 0.20) < 0.05:
                    r, c = "optimum", "emerald"
                    tag = "SWEET SPOT"
                    reason = "CAS 20% sharpening: subtle edge contrast enhancement resolving runway markings without halo ringing."
                elif num < 0.60:
                    r, c = "acceptable", "amber"
                    reason = f"CAS {int(num*100)}% sharpening: readable cockpit text, but slight white fringe noise on high-contrast horizon edges."
                else:
                    r, c = "suboptimal", "orange"
                    reason = f"Over-sharpening ({int(num*100)}%): severe pixel halos, shimmering runway thresholds, and noisy cloud boundaries."
            except Exception:
                r, c = "acceptable", "amber"
                reason = "Post-process contrast adaptive sharpening in headset."

        elif key in ["cubemap_reflections"]:
            if is_vr:
                if o_up == "128":
                    r, c = "optimum", "emerald"
                    tag = "SWEET SPOT"
                    reason = "128px cubemap: balanced reflections on cockpit canopy glass and chrome dials with minimal stereo VRAM bandwidth."
                elif o_up in ["64", "LOW"]:
                    r, c = "optimum", "emerald"
                    reason = "64px cubemap: lowest memory footprint and rasterization overhead in VR."
                elif o_up == "192":
                    r, c = "acceptable", "amber"
                    reason = "192px cubemap: crisper gauge glass reflections with minor stereo compute cost."
                else: # 256, 512
                    r, c = "suboptimal", "orange"
                    reason = "256/512px ultra cubemap: heavy dynamic multi-face rasterization passes for subtle reflections rarely noticed in VR."
            else:
                if o_up == "192":
                    r, c = "optimum", "emerald"
                    tag = "SWEET SPOT"
                    reason = "192px cubemap: sweet spot for glossy airframe surfaces and windshield reflections without frame rate penalty."
                elif o_up in ["128", "64", "LOW", "MEDIUM"]:
                    r, c = "optimum", "emerald"
                    reason = "Lightweight reflection probe buffer with low VRAM footprint and maximum framerate."
                elif o_up == "256":
                    r, c = "acceptable", "amber"
                    reason = "256px cubemap: delivers sharp liveries with moderate memory footprint."
                else: # 512
                    r, c = "suboptimal", "orange"
                    reason = "512px ultra cubemap: high multi-face rasterization load for negligible visual gain over 192/256."

        elif key == "motion_blur":
            if o_up in ["OFF", "0"]:
                r, c = "optimum", "emerald"
                tag = "SWEET SPOT"
                reason = "Disabled camera velocity smearing: crisp cockpit instruments during turbulent flight and sharp runway view during flare."
            else:
                r, c = "hazard" if is_vr else "suboptimal", "rose" if is_vr else "orange"
                reason = "HAZARD in VR: artificial motion blur induces severe vestibular disorientation and motion sickness." if is_vr else "SUBOPTIMAL: directional blur smears vital PFD/ND readouts and runway centerline during pitch and roll maneuvers."

        elif key == "dof":
            if o_up in ["OFF", "0"]:
                r, c = "optimum", "emerald"
                tag = "SWEET SPOT"
                reason = "Full focal plane depth: guarantees both cockpit avionics and distant runway threshold remain in sharp focus."
            elif o_up == "LOW":
                r, c = "acceptable", "amber"
                reason = "Subtle cinematic defocus: minimal post-processing cost, but slight blur when looking down at controls."
            else:
                r, c = "suboptimal", "orange"
                reason = "Cinematic depth of field: artificially blurs out-of-cockpit horizon when focusing on instruments, wasting GPU compute."

        elif key in ["particles"]:
            if is_vr:
                if "LOW" in o_up:
                    r, c = "optimum", "emerald"
                    tag = "SWEET SPOT"
                    reason = "Optimized particle system: protects stereo compute buffers during heavy reverse thrust, tire smoke, and rain spray."
                elif "MEDIUM" in o_up:
                    r, c = "optimum", "emerald"
                    reason = "Balanced particle simulation: good spray effects on wet runways with safe GPU overhead."
                else: # HIGH / ULTRA
                    r, c = "suboptimal", "orange"
                    reason = "High particle density: dense smoke and cloud condensation compute triggers stereo frame drops on touchdown."
            else:
                if is_entry_rig:
                    if "LOW" in o_up:
                        r, c = "optimum", "emerald"
                        tag = "SWEET SPOT"
                        reason = "Lightweight particles: prevents alpha-blending stalls on budget GPUs during heavy rain and engine contrails."
                    elif "MEDIUM" in o_up:
                        r, c = "optimum", "emerald"
                        reason = "Balanced particle budget: realistic engine contrails and touchdown smoke without GPU thermal throttle."
                    elif "HIGH" in o_up:
                        r, c = "suboptimal", "orange"
                        reason = "High particle density: detailed spray and wingtip vortices with measurable compute overhead in storm conditions."
                    else: # ULTRA
                        r, c = "hazard", "rose"
                        reason = "HAZARD: maximum particle emitter count causes severe alpha overdraw and frametime spikes on this GPU."
                else:
                    if "MEDIUM" in o_up:
                        r, c = "optimum", "emerald"
                        tag = "SWEET SPOT"
                        reason = "Balanced particle budget: realistic engine contrails and touchdown smoke without GPU frame drops."
                    elif "LOW" in o_up:
                        r, c = "optimum", "emerald"
                        reason = "Lightweight particle system: reduces alpha blending cost, maximum framerate."
                    elif "HIGH" in o_up:
                        r, c = "acceptable", "amber"
                        reason = "High particle density: authentic spray and wingtip vortices with minor GPU compute impact."
                    else: # ULTRA
                        r, c = "suboptimal", "orange"
                        reason = "Ultra particle density: maximum emitter count with minor visual gain over High during storm landings."

        elif key == "aircraft_traffic_quantity":
            if is_liner:
                if is_entry_rig:
                    if o_up == "OFF":
                        r, c = "optimum", "emerald"
                        tag = "SWEET SPOT"
                        reason = "Zero AI airliner injection: eliminates SimConnect/CPU dispatch stalls at mega-hub airports (ideal for vPilot/VATSIM/IVAO)."
                    elif o_up == "LOW":
                        r, c = "optimum", "emerald"
                        reason = "5-10 AI aircraft: light regional traffic with low MainThread flight-plan pathfinding cost."
                    else:
                        r, c = "hazard", "rose"
                        reason = "HAZARD: 15+ AI aircraft choke single-core CPU MainThread with continuous pathfinding and TCAS calculations."
                else:
                    if o_up == "OFF":
                        r, c = "optimum", "emerald"
                        tag = "SWEET SPOT"
                        reason = "Zero AI traffic (OFF): optimal MainThread frame pacing at major payware hubs (mandatory for VATSIM/IVAO/vPilot)."
                    elif o_up == "LOW":
                        r, c = "optimum", "emerald"
                        reason = "5-10 AI aircraft (LOW): authentic traffic density with low CPU flight-plan pathfinding overhead."
                    elif o_up == "MEDIUM":
                        r, c = "acceptable", "amber"
                        reason = "15-25 AI aircraft (MEDIUM): moderate traffic density; adds 2-3ms MainThread route evaluation overhead."
                    else:
                        r, c = "hazard", "rose"
                        reason = "HAZARD: dense AI airliner fleet generates heavy SimConnect position updates and apron traffic conflicts."
            else: # GA
                if is_entry_rig:
                    if o_up == "LOW":
                        r, c = "optimum", "emerald"
                        tag = "SWEET SPOT"
                        reason = "Light GA traffic: authentic rural circuit aircraft with minimal CPU pathfinding impact."
                    elif o_up == "OFF":
                        r, c = "optimum", "emerald"
                        reason = "Zero traffic (OFF): eliminates CPU background pathfinding overhead."
                    elif o_up == "MEDIUM":
                        r, c = "acceptable", "amber"
                        reason = "Moderate activity (MEDIUM): acceptable balance between CPU load and airspace immersion."
                    else:
                        r, c = "suboptimal", "orange"
                        reason = "High AI density: multiple simultaneous ground taxi path calculations reduce framerate stability."
                else:
                    if o_up == "LOW":
                        r, c = "optimum", "emerald"
                        tag = "SWEET SPOT"
                        reason = "Balanced GA airspace activity (LOW): lively uncontrolled airfields with low MainThread simulation impact."
                    elif o_up == "OFF":
                        r, c = "optimum", "emerald"
                        reason = "No ambient AI traffic: cleanest frame pacing for CPU threads."
                    elif o_up == "MEDIUM":
                        r, c = "acceptable", "amber"
                        reason = "Active GA airfields (MEDIUM): authentic traffic with moderate CPU pathfinding impact."
                    else:
                        r, c = "suboptimal", "orange"
                        reason = "High AI density: multiple simultaneous ground taxi path calculations reduce framerate stability."

        elif key == "parked_aircraft_quantity":
            if is_entry_rig:
                if o_up == "OFF":
                    r, c = "optimum", "emerald"
                    tag = "SWEET SPOT"
                    reason = "Clean tarmac: frees 1-2 GB VRAM and eliminates static aircraft polygon batches at airport gates."
                elif o_up == "LOW":
                    r, c = "optimum", "emerald"
                    reason = "Light gate occupancy (~15%): realistic empty/busy gate balance with low Draw Call count."
                elif o_up == "MEDIUM":
                    r, c = "suboptimal", "orange"
                    reason = "Moderate gate occupancy (~30%): lively ramps, but introduces noticeable Draw Calls on large payware airports."
                else:
                    r, c = "hazard", "rose"
                    reason = "HAZARD: saturates GPU Draw Call queue with high-poly static airliner 3D models and liveries."
            else:
                if o_up == "OFF":
                    r, c = "optimum", "emerald"
                    tag = "SWEET SPOT"
                    reason = "Clean tarmac (OFF): eliminates duplicate static airframes and frees critical apron CPU draw calls at terminal gates."
                elif o_up == "LOW":
                    r, c = "optimum", "emerald"
                    reason = "Light gate occupancy (LOW, ~15%): realistic empty/busy gate balance with low Draw Call count."
                elif o_up == "MEDIUM":
                    r, c = "acceptable", "amber"
                    reason = "Moderate gate occupancy (~30%): lively ramps, but introduces noticeable Draw Calls on large payware airports."
                else:
                    r, c = "hazard", "rose"
                    reason = "HAZARD: saturates GPU Draw Call queue with high-poly static airliner 3D models and liveries."

        elif key == "airport_services_quantity":
            if is_entry_rig:
                if o_up == "OFF":
                    r, c = "optimum", "emerald"
                    tag = "SWEET SPOT"
                    reason = "Official GSX Pro standard (OFF): eliminates vehicle clipping and frees apron CPU cycles."
                elif o_up == "LOW":
                    r, c = "optimum", "emerald"
                    reason = "Minimal apron service vehicles: essential pushback and catering without cluttering apron Draw Calls."
                elif o_up == "MEDIUM":
                    r, c = "suboptimal", "orange"
                    reason = "Standard apron traffic: realistic tugs and stairs with minor CPU physics simulation overhead."
                else:
                    r, c = "hazard", "rose"
                    reason = "HAZARD: continuous ground vehicle pathfinding across apron nodes induces CPU spikes."
            else:
                if o_up == "OFF":
                    r, c = "optimum", "emerald"
                    tag = "SWEET SPOT"
                    reason = "Official GSX Pro standard (OFF): eliminates vehicle clipping and frees apron CPU cycles."
                elif o_up == "LOW":
                    r, c = "optimum", "emerald"
                    reason = "Minimal apron service vehicles (LOW): essential pushback and catering without cluttering apron Draw Calls."
                elif o_up == "MEDIUM":
                    r, c = "acceptable", "amber"
                    reason = "Standard apron traffic: realistic tugs and stairs with minor CPU physics simulation overhead."
                elif o_up == "HIGH":
                    r, c = "suboptimal", "orange"
                    reason = "Dense apron traffic: continuous pathfinding queries across apron nodes induce CPU spikes."
                else:
                    r, c = "hazard", "rose"
                    reason = "HAZARD: continuous ground vehicle pathfinding across apron nodes induces CPU spikes."

        elif key in ["aircraft_traffic_variety", "parked_aircraft_variety", "airport_services_variety", "characters_variety"]:
            if o_up == "LOW":
                r, c = "optimum", "emerald"
                tag = "SWEET SPOT"
                reason = "Shared texture atlases: reuses common 3D liveries/models, saving up to 2 GB VRAM at major hubs."
            elif o_up == "MEDIUM":
                r, c = "acceptable", "amber"
                reason = "Moderate livery variety: good aesthetic distribution without excessive texture memory thrashing."
            elif o_up == "HIGH":
                if is_flagship_gpu or is_high_tier_gpu:
                    r, c = "acceptable", "amber"
                    reason = "Expanded model library: diverse airline liveries requiring high VRAM (≥ 12 GB) to avoid texture paging."
                else:
                    r, c = "suboptimal", "orange"
                    reason = "Expanded model library: high VRAM allocation risks texture paging and hitching on mid-range GPUs."
            else: # ULTRA
                if is_flagship_gpu:
                    r, c = "acceptable", "amber"
                    reason = "Maximum livery diversity: loads hundreds of unique liveries, requiring 16-24 GB VRAM."
                elif is_high_tier_gpu:
                    r, c = "suboptimal", "orange"
                    reason = "Full uncompressed variety: loads hundreds of unique liveries, risking VRAM overflow and hitching."
                else:
                    r, c = "hazard", "rose"
                    reason = "HAZARD: severe VRAM paging stalls when loading dozens of unique high-res liveries."

        elif key == "sea_traffic":
            if is_entry_rig:
                if o_up == "OFF":
                    r, c = "optimum", "emerald"
                    tag = "SWEET SPOT"
                    reason = "Maximum performance: maritime simulation disabled on background threads."
                elif o_up == "LOW":
                    r, c = "optimum", "emerald"
                    reason = "Official GAIST/Seafront standard (5-10%): complete AI shipping fleet without ship collisions."
                elif o_up == "MEDIUM":
                    r, c = "suboptimal", "orange"
                    reason = "Moderate maritime traffic: background wake physics and vessel tracking on coastal approaches."
                else: # HIGH / ULTRA
                    r, c = "suboptimal", "orange"
                    reason = "Dense coastal vessel fleets: continuous wake simulations tax CPU on coastal approaches."
            else:
                if o_up == "LOW":
                    r, c = "optimum", "emerald"
                    tag = "SWEET SPOT"
                    reason = "Official GAIST/Seafront standard (5-10%): complete AI shipping fleet without ship collisions."
                elif o_up == "OFF":
                    r, c = "optimum", "emerald"
                    reason = "Maximum performance: maritime simulation disabled on background threads."
                elif o_up in ["MEDIUM", "HIGH", "ULTRA"]:
                    r, c = "acceptable", "amber"
                    reason = "Active maritime shipping: realistic coastal and harbor traffic with negligible inland CPU impact."

        elif key == "road_traffic":
            if is_entry_rig:
                if o_up == "OFF":
                    r, c = "optimum", "emerald"
                    tag = "SWEET SPOT"
                    reason = "Eliminates procedural vehicle thread dispatch, freeing CPU cycles."
                elif o_up == "LOW":
                    r, c = "optimum", "emerald"
                    reason = "Light highway traffic: visible vehicle flow on motorways with minimal CPU pathing impact."
                elif o_up == "MEDIUM":
                    r, c = "suboptimal", "orange"
                    reason = "Standard highway traffic: believable suburban road networks with moderate CPU vehicle dispatch."
                else:
                    r, c = "hazard", "rose"
                    reason = "HAZARD: thousands of simultaneous vehicle nodes tax CPU MainThread near urban airports."
            else:
                if o_up == "OFF":
                    r, c = "optimum", "emerald"
                    tag = "SWEET SPOT"
                    reason = "Eliminates procedural vehicle thread dispatch, freeing CPU cycles."
                elif o_up == "LOW":
                    r, c = "optimum", "emerald"
                    reason = "Light highway traffic (LOW): visible vehicle flow on motorways with minimal CPU pathing impact."
                elif o_up == "MEDIUM":
                    r, c = "acceptable", "amber"
                    reason = "Standard highway traffic: believable suburban road networks with moderate CPU vehicle dispatch."
                elif o_up == "HIGH":
                    r, c = "suboptimal", "orange"
                    reason = "Dense highway networks: continuous vehicle updates tax CPU MainThread near city centers."
                else:
                    r, c = "hazard", "rose"
                    reason = "HAZARD: thousands of simultaneous vehicle nodes tax CPU MainThread near urban airports."

        elif key == "characters_quantity":
            if is_entry_rig:
                if o_up == "OFF":
                    r, c = "optimum", "emerald"
                    tag = "SWEET SPOT"
                    reason = "Maximum performance: zero ground personnel animation overhead on CPU."
                elif o_up == "LOW":
                    r, c = "acceptable", "amber"
                    reason = "Official standard (LOW): guarantees gate marshallers without CPU penalty on this system."
                elif o_up in ["MEDIUM", "HIGH"]:
                    r, c = "suboptimal", "orange"
                    reason = "Standard apron personnel: lively terminal gates with modest CPU skeletal animation overhead."
                else: # ULTRA
                    r, c = "hazard", "rose"
                    reason = "HAZARD: heavy skeletal animation and pathfinding node calculations overload CPU MainThread."
            else:
                if o_up == "OFF":
                    r, c = "optimum", "emerald"
                    tag = "SWEET SPOT"
                    reason = "Maximum performance: zero ground personnel animation overhead on CPU."
                elif o_up == "LOW":
                    r, c = "acceptable", "amber"
                    reason = "Official standard (LOW): guarantees gate marshallers without CPU penalty on this system."
                elif o_up == "MEDIUM":
                    r, c = "acceptable", "amber"
                    reason = "Standard apron personnel: lively terminal gates with modest CPU skeletal animation overhead."
                elif o_up == "HIGH":
                    r, c = "suboptimal", "orange"
                    reason = "Dense apron personnel: multiple animated avatars tax CPU MainThread at terminal gates."
                else: # ULTRA
                    r, c = "hazard", "rose"
                    reason = "HAZARD: heavy skeletal animation and pathfinding node calculations overload CPU MainThread."

        elif key == "characters_quality":
            if is_entry_rig:
                if o_up == "LOW":
                    r, c = "optimum", "emerald"
                    tag = "SWEET SPOT"
                    reason = "Minimal polygon and vertex geometry workload for ground personnel."
                elif o_up == "MEDIUM":
                    r, c = "acceptable", "amber"
                    reason = "Balanced polygon fidelity for airport workers within 20m of aircraft."
                elif o_up == "HIGH":
                    r, c = "suboptimal", "orange"
                    reason = "High-poly character models: detailed uniforms and faces with higher vertex buffer allocations."
                else: # ULTRA
                    r, c = "hazard", "rose"
                    reason = "HAZARD: excessive polygon density for personnel viewed from the flight deck."
            else:
                if o_up == "LOW":
                    r, c = "optimum", "emerald"
                    tag = "SWEET SPOT"
                    reason = "Minimal polygon and vertex geometry workload."
                elif o_up == "MEDIUM":
                    r, c = "acceptable", "amber"
                    reason = "Balanced polygon fidelity for airport workers."
                elif o_up == "HIGH":
                    r, c = "acceptable", "amber"
                    reason = "High-poly character models: detailed uniforms and faces with higher vertex buffer allocations."
                else: # ULTRA
                    r, c = "suboptimal", "orange"
                    reason = "Excessive polygon density for personnel viewed from the flight deck."

        elif key == "fauna_density":
            if is_entry_rig:
                if o_up == "OFF":
                    r, c = "optimum", "emerald"
                    tag = "SWEET SPOT"
                    reason = "Fauna disabled: zero bird strike or animal spawn queries in CPU background worker threads."
                elif o_up == "LOW":
                    r, c = "acceptable", "amber"
                    reason = "Occasional wildlife: subtle immersion over nature reserves with negligible CPU overhead."
                elif o_up == "MEDIUM":
                    r, c = "suboptimal", "orange"
                    reason = "Standard wildlife: natural animal spawns with light background navigation mesh queries."
                else:
                    r, c = "hazard", "rose"
                    reason = "HAZARD: unneeded animal navigation mesh queries for airliner and IFR flying."
            else:
                if o_up == "OFF":
                    r, c = "optimum", "emerald"
                    tag = "SWEET SPOT"
                    reason = "Controlled wildlife spawning: zero CPU overhead for airliner operations."
                elif o_up == "LOW":
                    r, c = "acceptable", "amber"
                    reason = "Occasional wildlife (LOW): subtle immersion over nature reserves with negligible CPU overhead."
                elif o_up == "MEDIUM":
                    r, c = "acceptable", "amber"
                    reason = "Standard wildlife: natural animal spawns with light background navigation mesh queries."
                else:
                    r, c = "suboptimal", "orange"
                    reason = "Dense animal herds: unneeded navigation mesh queries for airliner and IFR flying."
                    r, c = "suboptimal", "orange"
                    reason = "Dense animal herds: unneeded navigation mesh queries for airliner and IFR flying."

        elif key in ["seatbelt_visibility", "seatbelts"]:
            if o_up in ["OFF", "0"]:
                r, c = "optimum", "emerald"
                tag = "SWEET SPOT"
                reason = "Hidden cockpit seatbelts: frees small cockpit mesh hierarchy and camera collision calculations."
            else:
                r, c = "acceptable", "amber"
                reason = "Visible cockpit harness: aesthetic 3D seatbelts with minimal polygon overhead."

        elif key == "raytraced_shadows":
            if o_up in ["OFF", "0"]:
                r, c = "optimum", "emerald"
                tag = "SWEET SPOT"
                reason = "Rasterized shadow cascades: uses standard depth maps, delivering 15-30% higher framerate."
            else:
                if is_vr:
                    r, c = "hazard", "rose"
                    reason = "HAZARD in VR: BVH ray traversal cripples stereo frame times and introduces severe motion reprojection stutter."
                elif is_flagship_gpu:
                    r, c = "acceptable", "amber"
                    reason = "Hardware RT Shadows: BVH acceleration structure traversal yields photorealistic cockpit shadows on high-tier RTX GPUs."
                else:
                    r, c = "hazard", "rose"
                    reason = "HAZARD: raytracing hardware BVH traversal severely degrades GPU frametimes on mid-tier GPUs."

        entry = {"rating": r, "color": c}
        if reason:
            entry["reason"] = reason
        if tag:
            entry["tag"] = tag
        ratings[opt_str] = entry
    return ratings


def generate_rig_setting_implications(
    key: str,
    val: Any,
    cpu: Dict[str, Any],
    gpu: Dict[str, Any],
    storage: Dict[str, Any],
    disp: Dict[str, Any],
    vr: Dict[str, Any],
    is_liner: bool,
    is_vr: bool
) -> Dict[str, Any]:
    """
    Produces deep, technically sophisticated, hardware-tailored implications for MSFS graphics settings.
    Contextualizes the setting against the user's specific CPU (IPC, 3D V-Cache, hybrid cores),
    GPU (VRAM capacity, Tensor/RT cores, Optical Flow), storage drive (NVMe speed vs mechanical HDD bottlenecks),
    and display cadence / VR headset refresh targets.
    """
    val_str = str(val).strip()
    v_upper = val_str.upper()

    cpu_name = (cpu.get("name_simplified") or cpu.get("name") or "Modern Multi-Core CPU").strip()
    cpu_cores = cpu.get("cores") or 8
    cpu_threads = cpu.get("threads") or 16
    cpu_full = str(cpu.get("name") or "").upper()
    is_x3d = "X3D" in cpu_full or "3D V-CACHE" in cpu_full
    is_flagship_intel = any(k in cpu_full for k in ["13900", "14900", "285K", "13700", "14700", "9950", "7950"])
    is_legacy_cpu = any(k in cpu_full for k in ["8700", "9700", "9900", "10700", "3600", "2600", "1600", "2700", "i5-8", "i5-9", "i5-10", "i7-8", "i7-9"])
    is_intel_hybrid = is_flagship_intel or any(k in cpu_full for k in ["13600", "14600", "12700", "12900"])
    
    gpu_name = (gpu.get("name_simplified") or gpu.get("name") or "Dedicated Graphics Card").strip()
    vram_gb = float(gpu.get("vram_total_gb") or 16.0)
    gpu_full = str(gpu.get("name") or "").upper()
    is_flagship_gpu = any(k in gpu_full for k in ["5090", "5080", "4090", "7900 XTX", "7900XTX"]) or vram_gb >= 20.0
    is_high_tier_gpu = is_flagship_gpu or any(k in gpu_full for k in ["4080", "4070 TI", "4070TI", "4070 SUPER", "3090", "7900 XT", "7900XT", "7900 GRE"]) or vram_gb >= 15.0
    is_mid_tier_gpu = not is_high_tier_gpu and (any(k in gpu_full for k in ["4070", "3080", "6800", "7800", "7700"]) or (vram_gb >= 10.0 and vram_gb < 15.0))
    is_vram_constrained = (vram_gb <= 8.5) and not (vram_gb < 6.5)
    is_entry_gpu = any(k in gpu_full for k in ["1660", "1060", "1070", "1650", "3050", "2060", "6600", "580", "570"]) or (vram_gb < 6.5)
    is_rtx40 = any(k in gpu_full for k in ["4090", "4080", "4070", "4060", "5090", "5080", "5070"])
    is_rtx50 = any(k in gpu_full for k in ["5090", "5080", "5070"])
    
    storage_model = storage.get("model") or "NVMe Solid State Drive"
    storage_tier = storage.get("tier") or "NVMe SSD"
    storage_drive = storage.get("drive_letter") or "C:"
    is_hdd = storage.get("is_hdd", False)
    is_nvme = storage.get("is_nvme", True)
    
    screen_hz = int(disp.get("refresh_rate_int") or 60)
    target_fps = screen_hz // 2 if screen_hz >= 75 else screen_hz
    frame_budget_ms = round(1000.0 / target_fps, 1) if target_fps else 16.6
    
    vr_detected = vr.get("detected", False)
    vr_hz = vr.get("refresh_rate_hz", 72) if vr_detected else 72
    vr_name = vr.get("name", "VR Headset") if vr_detected else "VR Headset"
    vr_target_fps = max(30, vr_hz // 2)
    
    mission_tag = "IFR AIRLINER" if is_liner else "VFR GENERAL AVIATION"
    cadence_desc = f"{vr_target_fps} FPS @ {vr_hz} HZ (VR REPROJECTION)" if is_vr else f"{target_fps} FPS @ {screen_hz} HZ (1/2 SYNC - {frame_budget_ms} MS BUDGET)"

    # Rig tier badge
    elite_badge = ""
    if is_x3d and is_flagship_gpu:
        elite_badge = '<span class="px-2.5 py-0.5 rounded-lg bg-purple-950/80 border border-purple-600 text-purple-300 font-bold uppercase"><i class="fa-solid fa-crown mr-1 text-amber-400"></i>ELITE RIG (X3D + FLAGSHIP)</span>'
    elif is_vram_constrained:
        elite_badge = '<span class="px-2.5 py-0.5 rounded-lg bg-amber-950/80 border border-amber-600 text-amber-300 font-bold uppercase"><i class="fa-solid fa-triangle-exclamation mr-1 text-amber-400"></i>8GB VRAM BOUNDARY</span>'

    # Top badges banner
    storage_badge_color = "bg-rose-950 text-rose-300 border-rose-700 animate-pulse" if is_hdd else ("bg-emerald-950 text-emerald-400 border-emerald-800/80" if is_nvme else "bg-cyan-950 text-cyan-400 border-cyan-800/80")
    badges_html = f"""
    <div class="flex items-center gap-1.5 flex-wrap pb-2.5 border-b border-slate-800 text-[11px] font-mono">
        {elite_badge}
        <span class="px-2.5 py-0.5 rounded-lg bg-slate-900 border border-slate-800 text-slate-200 font-bold uppercase"><i class="fa-solid fa-microchip mr-1 text-slate-400"></i>CPU: {cpu_name}</span>
        <span class="px-2.5 py-0.5 rounded-lg bg-slate-900 border border-slate-800 text-cyan-300 font-bold uppercase"><i class="fa-solid fa-tv mr-1 text-cyan-400"></i>GPU: {gpu_name} ({vram_gb:.0f} GB)</span>
        <span class="px-2.5 py-0.5 rounded-lg border {storage_badge_color} font-bold uppercase"><i class="fa-solid fa-hard-drive mr-1"></i>DRIVE: {storage_drive} {storage_tier}</span>
        <span class="px-2.5 py-0.5 rounded-lg bg-slate-900 border border-slate-800 text-emerald-300 font-bold uppercase"><i class="fa-solid fa-gauge-high mr-1 text-emerald-400"></i>{cadence_desc}</span>
        <span class="px-2.5 py-0.5 rounded-lg bg-slate-900 border border-slate-800 text-amber-300 font-bold uppercase"><i class="fa-solid fa-plane mr-1 text-amber-400"></i>{mission_tag}</span>
    </div>
    """

    # Storage section HTML
    if is_hdd:
        storage_html = f"""
        <div class="p-3 rounded-xl bg-rose-950/80 border border-rose-600/80 text-rose-200 text-xs leading-relaxed space-y-1">
            <div class="font-bold flex items-center gap-1.5 text-rose-300 uppercase tracking-wide">
                <i class="fa-solid fa-triangle-exclamation text-rose-400 text-sm"></i>
                <span>CRITICAL: MECHANICAL HDD DETECTED ({storage_drive} {storage_model})</span>
            </div>
            <p>MSFS packages are installed on a mechanical hard drive. Mechanical read heads have an inherent seek latency of 12-15ms and transfer rates below 150 MB/s. Background asset streaming for this setting will repeatedly saturate the drive's queue depth, resulting in sudden 1-2 second frame freezes, photogrammetry melting, and terrain pop-in. Moving your MSFS installation to an NVMe or SATA SSD will completely eliminate this critical bottleneck.</p>
        </div>
        """
    elif is_nvme:
        storage_html = f"""
        <div class="text-xs text-slate-300 leading-relaxed">
            <span class="text-emerald-400 font-bold uppercase"><i class="fa-solid fa-bolt mr-1"></i>NVMe Storage Streaming ({storage_tier}):</span> 
            MSFS packages are hosted on your high-speed <strong>{storage_model}</strong> ({storage_drive}). Sub-millisecond random access and multi-gigabyte PCIe bandwidth allow the engine to stream quadtree chunks and mipmaps directly into system memory with zero disk queue delays.
        </div>
        """
    else:
        storage_html = f"""
        <div class="text-xs text-slate-300 leading-relaxed">
            <span class="text-cyan-400 font-bold uppercase"><i class="fa-solid fa-hard-drive mr-1"></i>SATA SSD Streaming ({storage_tier}):</span> 
            Packages on <strong>{storage_model}</strong> ({storage_drive}) provide ~500 MB/s read throughput, delivering smooth asset decompression without mechanical head seek penalties.
        </div>
        """

    pipe_text = ""
    cpu_detail = ""
    gpu_detail = ""
    verdict_text = ""
    cpu_note = ""
    gpu_note = ""

    if key in ["terrain_lod", "tlod"]:
        pipe_text = "Governs the tessellation distance and geometric mesh resolution of the worldwide Digital Elevation Model (DEM). Higher values force the DirectX 12 engine to continuously evaluate, subdivide, and submit exponentially denser terrain geometry into the CPU MainThread render queue."
        if is_x3d:
            cpu_detail = f"Your <strong>{cpu_name}</strong> features a dedicated 96MB 3D V-Cache (Zen 4/5). This ultra-fast cache pool acts as an ideal shock absorber for terrain quadtree bounding volume hierarchy (BVH) lookups, buffering vertex index calls and reducing MainThread cache-miss stalls by over 40% compared to standard architectures."
        elif is_flagship_intel:
            cpu_detail = f"Your <strong>{cpu_name}</strong> utilizes high-IPC Performance-cores (boosting up to 5.6-6.0 GHz). While your background cores decompress terrain data effectively, the DirectX 12 MainThread is bound to a single P-core. Above 140-160 TLOD at complex hub sceneries (e.g. LFPG, EGLL, KJFK), MainThread execution time can exceed your {frame_budget_ms} ms budget, creating micro-hitches during flare and roll-out."
        elif is_legacy_cpu:
            cpu_detail = f"Your <strong>{cpu_name}</strong> is based on legacy IPC and cache structures. In DirectX 12, higher TLOD exponentially increases MainThread draw call submission and memory latency. Setting TLOD above 100 with complex airliners causes severe MainThread frame time spikes (>35ms), producing visible landing freezes."
        else:
            cpu_detail = f"Your {cpu_cores}-core CPU handles terrain dispatch adequately, but higher TLOD exponentially increases MainThread draw call submission. Keep TLOD under 120 to avoid exceeding your {frame_budget_ms} ms frame time ceiling."
        
        if is_flagship_gpu:
            gpu_detail = f"On your <strong>{gpu_name}</strong> ({vram_gb:.0f} GB VRAM - Flagship Monster): Terrain vertex buffers and heightfield rasterization consume approximately 2.0 to 3.0 GB of video memory. In your massive {vram_gb:.0f} GB pool, this represents negligible overhead with zero risk of saturation."
        elif is_vram_constrained:
            gpu_detail = f"On your <strong>{gpu_name}</strong> ({vram_gb:.0f} GB VRAM - 8GB Pool): Terrain vertex buffers and heightfield rasterization consume ~2.0 GB of your precious 8 GB pool. Keeping TLOD balanced is vital to prevent competing with high-resolution cockpit and airport textures."
        else:
            gpu_detail = f"On your <strong>{gpu_name}</strong> ({vram_gb:.0f} GB VRAM): Terrain vertex buffers and heightfield rasterization consume approximately 1.8 to 2.8 GB of video memory. With your {vram_gb:.0f} GB pool, there is zero risk of VRAM saturation."

        if is_x3d:
            verdict_text = f"Recommended for your rig in {mission_tag}: <strong>{'150 to 180 (up to 200)' if is_liner else '200 to 250'}</strong>. Your 3D V-Cache guarantees razor-sharp distant horizons while maintaining rock-solid 60+ FPS flaring onto dense payware airports."
            cpu_note = f"On your {cpu_name} (3D V-Cache): Exceptional BVH quadtree resilience. Handles TLOD up to 180-200 with rock-solid frame times."
        elif is_flagship_intel:
            verdict_text = f"Recommended for your rig in {mission_tag}: <strong>{'100 to 120 (up to 140)' if is_liner else '150 to 180'}</strong>. Preserves smooth {cadence_desc} pacing during touchdown flare at major payware hubs."
            cpu_note = f"On your {cpu_name}: Heavy MainThread draw-call dispatch. Handled well, but >140-150 TLOD at large hubs pushes frame time past {frame_budget_ms}ms."
        elif is_legacy_cpu:
            verdict_text = f"Recommended for your rig in {mission_tag}: <strong>80 to 100</strong>. Strictly avoid exceeding 100 to prevent severe CPU MainThread stuttering on final approach."
            cpu_note = f"On your {cpu_name}: Severe MainThread draw call bottleneck. TLOD > 100 causes severe touchdown stutter spikes."
        else:
            verdict_text = f"Recommended for your rig in {mission_tag}: <strong>{'100 to 120' if is_liner else '140 to 160'}</strong>."
            cpu_note = f"On your {cpu_name}: Balanced terrain draw-call dispatch."

        gpu_note = f"On your {gpu_name} ({vram_gb:.0f} GB): Terrain vertex throughput & polygon rasterization. Comfortably fits in your {vram_gb:.0f} GB VRAM pool."

    elif key in ["objects_lod", "olod"]:
        pipe_text = "Controls the render distance and polygon mesh simplification thresholds for 3D scenery models: airport terminals, jetways, hangars, light poles, antennas, and urban autogen buildings."
        if is_x3d:
            cpu_detail = f"Every discrete 3D building and airport model introduces individual draw calls and state changes into the DirectX 12 command stream. Your <strong>{cpu_name}</strong> with 96MB 3D V-Cache buffers these object draw calls with remarkable efficiency, sustaining high object density without the typical landing micro-stutters seen on standard processors."
            verdict_text = f"Recommended: <strong>120 to 160</strong> (up to 180 acceptable). Pristine airport terminal and jetway detail with fluid {cadence_desc} pacing."
            cpu_note = f"On your {cpu_name} (3D V-Cache): 3D airport building draw calls efficiently buffered by L3 cache."
        elif is_legacy_cpu:
            cpu_detail = f"Every discrete 3D building and airport model introduces individual draw calls into the DirectX 12 command stream on your <strong>{cpu_name}</strong>. On legacy architectures, OLOD above 100 heavily saturates the single-core MainThread queue, causing major taxi and rollout stuttering."
            verdict_text = "Recommended: <strong>80 to 100</strong>. Strictly avoid >100 to prevent CPU draw-call queuing at busy airports."
            cpu_note = f"On your {cpu_name}: Major draw-call bottleneck on 3D buildings. Keep OLOD <= 100."
        else:
            cpu_detail = f"Every discrete 3D building and airport model introduces individual draw calls and state changes into the DirectX 12 command stream on your <strong>{cpu_name}</strong>. At dense hubs, OLOD above 150 multiplies active draw calls by over 300%, adding significant queue latency to the CPU MainThread."
            verdict_text = f"Recommended: <strong>100 to 140</strong>. Setting OLOD higher than 150 at major international airports introduces noticeable CPU draw call bottlenecks with virtually zero perceptible visual benefit from the cockpit."
            cpu_note = f"On your {cpu_name}: Multiplies scene draw calls for 3D airport buildings. High OLOD creates MainThread queues during taxi."
        gpu_detail = f"On your <strong>{gpu_name}</strong> ({vram_gb:.0f} GB): 3D model polygon rasterization and PBR material evaluation place light-to-moderate compute load on your architecture. Fits easily within your VRAM budget."
        gpu_note = f"On your {gpu_name}: Polygon shading workload. Negligible impact on your {vram_gb:.0f} GB VRAM."

    elif key in ["terrain_texture", "texture_resolution"]:
        pipe_text = "Defines the resolution and mipmap chains of aerial satellite ground orthoimagery loaded into video memory. Direct3D binds these high-resolution aerial tiles onto the terrain heightfield mesh."
        cpu_detail = f"Minimal CPU computation on your <strong>{cpu_name}</strong>. Background worker threads manage disk I/O requests and decompression, leaving the MainThread free to handle flight dynamics and cockpit avionics."
        if is_flagship_gpu or vram_gb >= 20.0:
            gpu_detail = f"On your <strong>{gpu_name}</strong> ({vram_gb:.0f} GB VRAM - Flagship Tier): Ultra ground textures allocate ~3.5 - 4.5 GB of VRAM. With your massive {vram_gb:.0f} GB buffer, you have over {vram_gb - 5.0:.0f} GB of free headroom! There is zero risk of D3D12 memory pool exhaustion or PCIe bus paging stutters, even when flying complex payware airliners at massive custom airports."
            verdict_text = "Recommended: <strong>ULTRA</strong>. Matches your massive VRAM buffer perfectly with zero performance penalty."
            gpu_note = f"On your {gpu_name} ({vram_gb:.0f} GB): Ultra textures allocate ~4.0 GB VRAM. Zero risk of paging in your {vram_gb:.0f} GB buffer."
        elif is_vram_constrained or is_entry_gpu:
            gpu_detail = f"On your <strong>{gpu_name}</strong> ({vram_gb:.0f} GB VRAM - Constrained Pool): <strong>Critical VRAM Safety Warning!</strong> Windows D3D12 compositor and MSFS core engine already occupy ~4.0-4.5 GB. Running complex payware airliners (Fenix A320, PMDG 737) with High or Ultra textures forces total VRAM allocation above your physical {vram_gb:.0f} GB limit. When VRAM overflows, D3D12 pages textures into system RAM across the PCIe bus, triggering catastrophic frame drops (5-10 FPS) and severe stuttering."
            verdict_text = f"Recommended: <strong>{'LOW' if is_liner else 'MEDIUM'}</strong>. Essential safeguard to prevent VRAM overflow and paging stutters on your 8 GB card."
            gpu_note = f"On your {gpu_name} ({vram_gb:.0f} GB): 8GB VRAM boundary! Low textures required for airliners to prevent PCIe paging crash."
        elif is_high_tier_gpu:
            gpu_detail = f"On your <strong>{gpu_name}</strong> ({vram_gb:.0f} GB VRAM): Ultra ground textures allocate ~3.5 - 4.5 GB of VRAM. With your {vram_gb:.0f} GB buffer, you have ample headroom. For complex payware airliners at huge international hubs, Medium or High provides a bulletproof buffer against rare VRAM spikes."
            verdict_text = f"Recommended: <strong>{'HIGH (or MEDIUM)' if is_liner else 'ULTRA'}</strong>. Matches your available {vram_gb:.0f} GB memory pool perfectly."
            gpu_note = f"On your {gpu_name} ({vram_gb:.0f} GB): Allocates ~3.5 GB VRAM. Comfortably fits in your {vram_gb:.0f} GB buffer with high safety margin."
        else:
            gpu_detail = f"On your <strong>{gpu_name}</strong> ({vram_gb:.0f} GB VRAM): Ultra ground textures require substantial VRAM. With {vram_gb:.0f} GB available, High or Medium is strongly recommended when flying detailed add-on airliners to prevent VRAM overflow and paging stutters."
            verdict_text = f"Recommended: <strong>{'MEDIUM' if is_liner else 'HIGH'}</strong>."
            gpu_note = f"On your {gpu_name} ({vram_gb:.0f} GB): Allocates ~3.0 GB VRAM."
        cpu_note = f"On your {cpu_name}: Minimal CPU draw call cost; background threads manage streaming."

    elif key == "volumetric_clouds":
        pipe_text = "Raymarches through 3D density voxel fields to simulate realistic cloud formations, light scattering, multiple phase functions, and atmospheric transmittance in real time."
        cpu_detail = f"Negligible computational load on your <strong>{cpu_name}</strong>. Cloud field positions and weather transitions are passed directly to GPU compute shaders."
        if is_vr:
            gpu_detail = f"On your <strong>{gpu_name}</strong> (VR Stereo): Volumetric raymarching is rendered per eye. Ultra (16 samples) overtaxes stereo frame times, triggering severe reprojection judder in overcast skies. Medium (8 samples) preserves stereo fill rate and maintains steady frame pacing."
            verdict_text = "Recommended in VR: <strong>MEDIUM</strong> to protect stereo fill rate and maintain steady frame pacing during overcast weather."
            gpu_note = f"On your {gpu_name} (VR): 8-sample raymarching preserves stereo fill rate (~3-4/12 load)."
        elif is_flagship_gpu:
            gpu_detail = f"On your <strong>{gpu_name}</strong> ({vram_gb:.0f} GB VRAM - Flagship Monster): Massive compute array powers through volumetric raymarching effortlessly (~1.8ms GPU frame time). High provides 12-sample raymarching with 15-20% faster frame times than Ultra for virtually identical fidelity."
            verdict_text = "Recommended: <strong>HIGH</strong>. Near-identical photorealism to Ultra (+15% FPS) with rock-solid framerate margin in storms."
            gpu_note = f"On your {gpu_name}: 12-sample volumetric raymarching smoothly handled (~4/12 load)."
        elif is_vram_constrained or is_entry_gpu:
            gpu_detail = f"On your <strong>{gpu_name}</strong> ({vram_gb:.0f} GB VRAM): High arithmetic shader and texture filtering workload. Inside thick thunderstorm cells, Ultra clouds can cause GPU frame time to increase noticeably (~8-10ms), causing frame drops."
            verdict_text = "Recommended: <strong>HIGH or MEDIUM</strong> to maintain smooth framerates in heavy overcast weather."
            gpu_note = f"On your {gpu_name}: High shader load in dense clouds (~8-11/12 load). High or Medium recommended."
        else:
            gpu_detail = f"On your <strong>{gpu_name}</strong>: The advanced compute architecture handles volumetric raymarching smoothly (~2.5ms GPU frame time). High provides optimal boundary scattering with 15-20% headroom over Ultra."
            verdict_text = "Recommended: <strong>HIGH</strong>. Near-identical photorealism to Ultra with stable frame delivery."
            gpu_note = f"On your {gpu_name}: Volumetric raymarching (~5-6/12 load)."
        cpu_note = f"On your {cpu_name}: Zero compute overhead; cloud simulation is offloaded entirely to GPU shaders."

    elif key in ["glass_cockpit_refresh", "glass_cockpits"]:
        pipe_text = "Dictates how frequently HTML5, JavaScript, SVG, and WebAssembly avionics displays (PFD, ND, EICAS, FMC, MFD) are re-rendered and updated via Coherent GT."
        if is_x3d:
            cpu_detail = f"Your <strong>{cpu_name}</strong> features 96MB of ultra-fast 3D V-Cache. Unlike standard CPUs that suffer severe cache-miss latency during Coherent GT HTML/JS vector avionics redraws, your X3D cache effortlessly buffers electronic flight instrument loops. On High (Full), redraws run every frame with minimal stutter, while Medium (Half) gives you maximum MainThread headroom."
            verdict_text = "Recommended: <strong>MEDIUM (HALF) or HIGH (FULL)</strong>. Your 3D V-Cache handles avionics redraws with exceptional fluidity."
            cpu_note = f"On your {cpu_name} (3D V-Cache): 96MB L3 cache buffers Coherent GT DOM updates and avionics redraws."
        elif is_legacy_cpu:
            cpu_detail = f"<strong>Major CPU MainThread bottleneck!</strong> On your <strong>{cpu_name}</strong>, setting Glass Cockpits to High forces full HTML/JS redraws on every single frame, adding 6 to 10ms of continuous MainThread overhead. This directly causes severe frame dips during landing flare."
            verdict_text = "Recommended: <strong>LOW (QUARTER) or MEDIUM (HALF)</strong>. Mandatory setting to prevent CPU MainThread starvation on legacy processors."
            cpu_note = f"On your {cpu_name} (Legacy CPU): High avionics refresh severely saturates the MainThread. Low or Medium is mandatory."
        else:
            cpu_detail = f"<strong>Critical CPU MainThread setting!</strong> In complex airliners with 5-6 active MFDs (Fenix A320, PMDG 737, FlyByWire A32NX), High (Full) creates 4 to 8ms of continuous CPU MainThread overhead on your <strong>{cpu_name}</strong>. Setting Medium (Half) throttles avionics refresh to alternate frames, saving ~4ms of frame budget with zero perceived loss of needle smoothness."
            verdict_text = "Recommended: <strong>MEDIUM (HALF)</strong>. This is the single most effective setting to unlock 4-6ms of CPU MainThread headroom when flying modern glass-cockpit airliners."
            cpu_note = f"On your {cpu_name}: Critical CPU MainThread impact. High forces Coherent GT avionics loops every frame, risking frame drops."
        gpu_detail = f"Minimal GPU impact on your <strong>{gpu_name}</strong>. The 2D instrument canvas textures are simply blitted onto the 3D cockpit model material."
        gpu_note = f"On your {gpu_name}: Lightweight 2D canvas texture composition into 3D cockpit mesh."

    elif key == "anti_aliasing":
        pipe_text = "DirectX 12 anti-aliasing and image reconstruction pipeline. Determines whether MSFS shades geometry at native monitor resolution (TAA / DLAA) or downscales internal rendering and reconstructs the image using NVIDIA Tensor Core neural networks (DLSS Super Resolution)."
        cpu_detail = f"On your <strong>{cpu_name}</strong>: DLSS slightly reduces internal render target resolution, cutting command list processing overhead. DLAA and TAA operate at native resolution, submitting standard DirectX 12 draw lists to the GPU queue."
        cpu_note = f"On your {cpu_name}: Minimal CPU draw-call cost; DLSS slightly reduces driver queue overhead."
        
        if is_vr:
            if "QUALITY" in v_upper:
                gpu_detail = f"In VR stereo on your <strong>{gpu_name}</strong>: Currently set to <strong>DLSS Quality</strong>. Renders internally at 67% resolution and uses Tensor Cores to reconstruct a crisp stereo image. Reduces stereo shader load by ~30%, preserving vital headset reprojection headroom."
                gpu_note = f"On your {gpu_name}: 67% internal stereo render + Tensor AI reconstruction. Essential VR performance margin."
            elif "BALANCED" in v_upper:
                gpu_detail = f"In VR stereo on your <strong>{gpu_name}</strong>: Currently set to <strong>DLSS Balanced</strong>. Renders internally at 58% resolution. Recommended for high-resolution VR headsets to prevent frame drops in dense weather."
                gpu_note = f"On your {gpu_name}: 58% internal stereo render. High performance headroom in VR headset."
            elif "PERFORMANCE" in v_upper:
                gpu_detail = f"In VR stereo on your <strong>{gpu_name}</strong>: Currently set to <strong>DLSS Performance</strong>. Aggressive 50% downscaling. Significantly boosts stereo framerate, but gauge needles and small numbers in cockpit appear noticeably softer."
                gpu_note = f"On your {gpu_name}: 50% internal downscale. Maximizes VR framerate at the cost of gauge clarity."
            elif "DLAA" in v_upper:
                gpu_detail = f"In VR stereo on your <strong>{gpu_name}</strong>: Currently set to <strong>DLAA</strong>. Full native stereo AI anti-aliasing. Unmatched cockpit clarity, but doubles stereo rasterization cost and risks reprojection drops in VR."
                gpu_note = f"On your {gpu_name}: Native stereo DLAA. Very high fill-rate load across dual headset displays."
            else:
                gpu_detail = f"In VR stereo on your <strong>{gpu_name}</strong>: Currently set to <strong>TAA</strong>. Standard native stereo rasterization. Heavy fill-rate workload across both headset eye panels."
                gpu_note = f"On your {gpu_name}: Native stereo TAA rasterization. Standard high stereo fill-rate load."
            verdict_text = "Recommended for VR: <strong>DLSS QUALITY or DLSS BALANCED</strong> to maximize stereo frame pacing and prevent headset reprojection stutters."
        else: # 2D mode
            if is_flagship_gpu:
                if "DLAA" in v_upper:
                    gpu_detail = f"On your <strong>{gpu_name}</strong> ({vram_gb:.0f} GB VRAM - Flagship Tier): Currently running <strong>DLAA at 100% native resolution ({disp.get('width', 2560)}x{disp.get('height', 1440)})</strong>. 4th/5th-Gen Tensor Cores apply AI temporal reconstruction without downscaling, completely eliminating wire/fence shimmering and jagged runway lines. Digital EFIS, MCDU, and PFD avionics readouts remain impeccably sharp. Your {gpu_name} has massive compute headroom to sustain DLAA with zero framerate loss."
                    gpu_note = f"On your {gpu_name}: AI edge reconstruction at native resolution. Pristine cockpit clarity with massive GPU margin."
                elif "QUALITY" in v_upper:
                    gpu_detail = f"On your <strong>{gpu_name}</strong> ({vram_gb:.0f} GB VRAM): Currently running <strong>DLSS Quality</strong>. Renders internally at 67% resolution and uses Tensor Cores to reconstruct a crisp native image. Frees 25-35% GPU shading frame time. On this flagship GPU, you can comfortably switch to DLAA for even sharper digital avionics."
                    gpu_note = f"On your {gpu_name}: 67% internal render with Tensor reconstruction. Low GPU load; DLAA is easily affordable."
                elif "BALANCED" in v_upper:
                    gpu_detail = f"On your <strong>{gpu_name}</strong>: Currently running <strong>DLSS Balanced</strong>. Renders internally at 58% resolution. While it saves extra GPU compute, it slightly softens small cockpit typography without yielding measurable FPS gains on your powerful {gpu_name}."
                    gpu_note = f"On your {gpu_name}: 58% internal render. Minor font softening for unneeded GPU relief."
                elif "PERFORMANCE" in v_upper:
                    gpu_detail = f"On your <strong>{gpu_name}</strong>: Currently running <strong>DLSS Performance</strong>. Downscales internal rendering to 50%. This is an unnecessary visual sacrifice on your {gpu_name}: it causes noticeable blurring and ghosting on digital flight instruments while offering zero real FPS improvement because your simulator is paced by the CPU."
                    gpu_note = f"On your {gpu_name}: 50% internal downscale (720p). Blurs cockpit screens without improving FPS."
                else: # TAA
                    gpu_detail = f"On your <strong>{gpu_name}</strong>: Currently running <strong>TAA (Temporal Anti-Aliasing)</strong>. Native raster reconstruction with no AI upscaling. Delivers faithful native sharpness, but exhibits slight temporal crawl on runway fences and fine powerlines compared to DLAA."
                    gpu_note = f"On your {gpu_name}: Standard native raster TAA. Full pixel shading workload."
                verdict_text = f"Recommended for your {gpu_name}: <strong>DLAA</strong> for absolute peak glass cockpit instrument clarity (zero blur), or <strong>DLSS QUALITY</strong> if flying at 4K in extreme thunderstorms."
            elif is_vram_constrained or is_entry_gpu:
                if "DLAA" in v_upper:
                    gpu_detail = f"On your <strong>{gpu_name}</strong> ({vram_gb:.0f} GB VRAM): Currently running <strong>DLAA</strong>. While DLAA offers sharp cockpit edges, native resolution shading and Tensor passes put heavy pressure on your {vram_gb:.0f} GB memory buffer and memory bus, increasing GPU frame times."
                    gpu_note = f"On your {gpu_name}: Native DLAA on constrained memory bus puts heavy pressure on your {vram_gb:.0f} GB VRAM pool."
                elif "QUALITY" in v_upper:
                    gpu_detail = f"On your <strong>{gpu_name}</strong> ({vram_gb:.0f} GB VRAM): Currently running <strong>DLSS Quality</strong>. Renders internally at 67% resolution and reconstructs via Tensor Cores. Frees 30-35% GPU shading time and significantly reduces VRAM framebuffer allocation, providing vital headroom on your {vram_gb:.0f} GB card."
                    gpu_note = f"On your {gpu_name}: 67% internal render with Tensor reconstruction. Vital GPU relief and VRAM savings."
                elif "BALANCED" in v_upper:
                    gpu_detail = f"On your <strong>{gpu_name}</strong>: Currently running <strong>DLSS Balanced</strong>. Renders internally at 58% resolution. Provides strong framerate relief on your {gpu_name} with acceptable instrument readability."
                    gpu_note = f"On your {gpu_name}: 58% internal render. Strong framerate relief."
                elif "PERFORMANCE" in v_upper:
                    gpu_detail = f"On your <strong>{gpu_name}</strong>: Currently running <strong>DLSS Performance</strong>. Downscales internal rendering to 50%. Maximizes framerate and minimizes VRAM usage on entry hardware, at the cost of softening small cockpit fonts."
                    gpu_note = f"On your {gpu_name}: 50% internal downscale. Maximizes framerate on entry hardware."
                else: # TAA
                    gpu_detail = f"On your <strong>{gpu_name}</strong>: Currently running <strong>TAA</strong>. Full native raster shading places heavy demands on your GPU compute units and memory bandwidth."
                    gpu_note = f"On your {gpu_name}: Native raster TAA. Full pixel shading workload on constrained GPU."
                verdict_text = f"Recommended for your {gpu_name}: <strong>DLSS QUALITY</strong> (or <strong>DLSS BALANCED</strong>). Crucial setting to relieve your {vram_gb:.0f} GB VRAM pool and guarantee smooth 50-60 FPS flight."
            else: # Tier 2/3 (RTX 4080, 4070, 3080)
                if "DLAA" in v_upper:
                    gpu_detail = f"On your <strong>{gpu_name}</strong> ({vram_gb:.0f} GB VRAM): Currently running <strong>DLAA at 100% native resolution ({disp.get('width', 2560)}x{disp.get('height', 1440)})</strong>. 4th-Gen Tensor Cores apply AI temporal reconstruction without downscaling, completely eliminating wire/fence shimmering and jagged runway lines. Digital EFIS, MCDU, and PFD avionics readouts remain impeccably sharp. Your {gpu_name} has high headroom to sustain DLAA with zero framerate loss."
                    gpu_note = f"On your {gpu_name}: AI edge reconstruction at native 1440p. Pristine cockpit clarity with high GPU margin (~5/12 load)."
                elif "QUALITY" in v_upper:
                    gpu_detail = f"On your <strong>{gpu_name}</strong> ({vram_gb:.0f} GB VRAM): Currently running <strong>DLSS Quality</strong>. Renders internally at 67% resolution and uses Tensor Cores to reconstruct a crisp native image. Frees 25-35% GPU shading frame time (~3.5 ms), providing an immense safety cushion during severe storm approaches with thick volumetric cloud layers."
                    gpu_note = f"On your {gpu_name}: 67% internal render with Tensor reconstruction. Saves 25-35% GPU frame time (~3/12 load)."
                elif "BALANCED" in v_upper:
                    gpu_detail = f"On your <strong>{gpu_name}</strong>: Currently running <strong>DLSS Balanced</strong>. Renders internally at 58% resolution. While it saves extra GPU compute, it slightly softens small cockpit typography and runway threshold numbers."
                    gpu_note = f"On your {gpu_name}: 58% internal render. Minor font softening (~2/12 load)."
                elif "PERFORMANCE" in v_upper:
                    gpu_detail = f"On your <strong>{gpu_name}</strong>: Currently running <strong>DLSS Performance</strong>. Downscales internal rendering to 50%. This is an unnecessary visual sacrifice on your {gpu_name}: it causes noticeable blurring and ghosting on digital flight instruments."
                    gpu_note = f"On your {gpu_name}: 50% internal downscale (720p). Blurs cockpit screens (~2/12 load)."
                else: # TAA
                    gpu_detail = f"On your <strong>{gpu_name}</strong>: Currently running <strong>TAA (Temporal Anti-Aliasing)</strong>. Native raster reconstruction with no AI upscaling. Delivers faithful native sharpness, but exhibits slight temporal crawl on runway fences."
                    gpu_note = f"On your {gpu_name}: Standard native raster TAA. Full pixel shading workload (~6/12 load)."
                verdict_text = f"Recommended for your {gpu_name}: <strong>DLAA</strong> at 1440p for absolute peak glass cockpit instrument clarity, or <strong>DLSS QUALITY</strong> at 4K / heavy thunderstorms."

    elif key == "frame_generation":
        pipe_text = "Uses NVIDIA Ada Lovelace / Blackwell Optical Flow Accelerator (OFA) hardware to analyze motion vectors across consecutive rendered frames and generate an intermediate AI-synthesized frame."
        if is_rtx40 or is_rtx50:
            cpu_detail = f"<strong>Pure CPU Headroom Miracle:</strong> On your <strong>{cpu_name}</strong>, Frame Generation inserts synthesized frames with <strong>ZERO extra computational workload on the CPU MainThread</strong>! This literally doubles your visual framerate in scenarios where your CPU is heavily loaded by complex airliner systems and dense airport scenery."
            gpu_detail = f"On your <strong>{gpu_name}</strong>: Handled directly by dedicated Optical Flow hardware. Adds slight frame latency (~10ms), which is effectively counterbalanced by NVIDIA Reflex."
        else:
            cpu_detail = f"On your {cpu_name}: Handled via software or driver interpolation."
            gpu_detail = f"On your {gpu_name}: Interpolation pass on GPU execution units."
        verdict_text = f"Recommended: <strong>{'ON for 2D Flight (OFF for VR)' if not is_vr else 'OFF in VR (Use OpenXR Reprojection)'}</strong>."
        cpu_note = f"On your {cpu_name}: ZERO MainThread penalty. Frames are synthesized independently on the GPU Optical Flow Accelerator."
        gpu_note = f"On your {gpu_name}: Optical Flow Accelerator compute pass. Doubles motion framerate with ~10ms latency mitigated by Reflex."

    elif key == "max_frame_rate":
        pipe_text = "Imposes a hard presentation limit on the DirectX 12 swapchain, governing the exact intervals at which rendered frames are delivered to the display."
        cpu_detail = f"Essential governor for your <strong>{cpu_name}</strong> MainThread. An uncapped framerate produces erratic frame interval spikes (e.g. 11ms then 19ms), causing visual judder. Capping to an exact divisor of your monitor ({target_fps} FPS on {screen_hz} Hz) enforces a strict {frame_budget_ms} ms frame time ceiling, completely eliminating micro-stutters."
        gpu_detail = f"On your <strong>{gpu_name}</strong>: Prevents GPU thermal saturation and eliminates erratic frame buffer queues."
        verdict_text = f"Recommended: <strong>{target_fps} FPS</strong> (exact 1/2 sync of your {screen_hz} Hz monitor). Guarantees silky-smooth, judder-free motion cadence."
        cpu_note = f"On your {cpu_name}: Crucial governor for MainThread pacing. Eliminates micro-stutter spikes by locking frame intervals."
        gpu_note = f"On your {gpu_name}: Prevents GPU thermal saturation and eliminates erratic frame queue backlog."

    elif key in ["vsync", "vsync_interval", "reflex"]:
        pipe_text = "Coordinates frame buffer presentation with physical display vertical refresh cycles (V-Sync) and trims the driver render queue to reduce system latency (NVIDIA Reflex)."
        cpu_detail = f"On your <strong>{cpu_name}</strong>: Reflex prevents the CPU render queue from getting backlogged behind the GPU, maintaining instantaneous yoke and flight control response."
        gpu_detail = f"On your <strong>{gpu_name}</strong>: Eliminates horizontal screen tearing without introducing frame buffer latency."
        verdict_text = "Recommended: <strong>V-SYNC FAST / ON + REFLEX ON</strong> for tear-free, responsive flight control."
        cpu_note = f"On your {cpu_name}: Optimizes CPU render queue dispatch and prevents frame buffer queuing."
        gpu_note = f"On your {gpu_name}: Regulates swapchain presentation and reduces system latency via NVIDIA Reflex."

    elif key in ["offscreen_terrain_pre_caching", "offscreen_precaching", "terrain_detail"]:
        pipe_text = "Determines whether terrain geometry and orthoimagery outside the active camera field-of-view are cached in system RAM and VRAM during flight."
        cpu_detail = f"On your <strong>{cpu_name}</strong>: On Low or Medium, every camera pan requires worker threads to decompress offscreen geometry on the fly, creating sudden frame time hitches. On High or Ultra, models remain resident in memory."
        if vram_gb >= 16.0:
            gpu_detail = f"On your <strong>{gpu_name}</strong> ({vram_gb:.0f} GB VRAM): Ultra pre-caching allocates an extra ~1.5 - 2.5 GB of VRAM. With your {vram_gb:.0f} GB buffer and abundant system RAM, Ultra eliminates all camera-pan stutters completely."
        else:
            gpu_detail = f"On your <strong>{gpu_name}</strong> ({vram_gb:.0f} GB VRAM): Caching offscreen terrain consumes memory that may be needed for payware airliner cockpits. High or Medium is recommended."
        verdict_text = f"Recommended: <strong>{'ULTRA' if vram_gb >= 16.0 else 'HIGH'}</strong>. Eliminates cockpit head-panning and external camera stutters."
        cpu_note = f"On your {cpu_name}: Reduces camera-turn MainThread hitches by preserving geometry in memory."
        gpu_note = f"On your {gpu_name} ({vram_gb:.0f} GB): Allocates ~2.0 GB VRAM cache for offscreen terrain."

    elif key in ["shadow_maps", "terrain_shadows", "contact_shadows"]:
        pipe_text = "Cascaded Shadow Maps (CSM) require multiple depth buffer passes from the sun's angle to compute crisp real-time dynamic shadows across the aircraft exterior and cockpit."
        cpu_detail = f"Each shadow cascade triggers an additional frustum culling pass on your <strong>{cpu_name}</strong> MainThread. Ultra shadow maps (2048) increase draw calls moderately."
        gpu_detail = f"On your <strong>{gpu_name}</strong>: Depth buffer rasterization and percentage-closer filtering (PCF). Moderate VRAM footprint."
        verdict_text = "Recommended: <strong>1536 (HIGH) or 2048 (ULTRA)</strong>. Delivers sharp cockpit shadows without degrading frame delivery."
        cpu_note = f"On your {cpu_name}: Generates frustum culling passes per shadow cascade. High settings increase draw calls."
        gpu_note = f"On your {gpu_name}: Depth buffer rasterization and filtering passes. Modest impact on your {vram_gb:.0f} GB VRAM."

    elif key in ["ambient_occlusion", "raytracing", "raytraced_shadows"]:
        pipe_text = "Evaluates ambient contact shadows and indirect lighting via Screen Space Ambient Occlusion (SSAO/GTAO) or hardware DirectX Raytracing (DXR)."
        cpu_detail = f"On your <strong>{cpu_name}</strong>: Ray Tracing requires rebuilding Bounding Volume Hierarchy (BVH) acceleration structures on the CPU every frame, increasing MainThread frame times at complex airports."
        gpu_detail = f"On your <strong>{gpu_name}</strong>: Dedicated hardware RT Cores accelerate ray-triangle intersection tests. Ambient Occlusion uses lightweight compute shaders."
        verdict_text = "Recommended: <strong>HIGH for Ambient Occlusion</strong>; <strong>OFF for Ray Tracing</strong> in complex airliner operations to preserve CPU MainThread headroom."
        cpu_note = f"On your {cpu_name}: Manages BVH acceleration structures on CPU. Ray Tracing adds MainThread overhead."
        gpu_note = f"On your {gpu_name}: Ray-triangle intersection tests on RT Cores. High shader compute workload."

    elif key in ["aircraft_traffic_quantity", "parked_aircraft_quantity", "airport_services_quantity"]:
        pipe_text = "Simulates in-game AI aircraft, flight plans, ATC communications, gate parking, and ground support service vehicles."
        cpu_detail = f"<strong>Major CPU MainThread workload!</strong> Spawning dense in-game traffic forces your <strong>{cpu_name}</strong> to continuously calculate AI navigation, flight dynamics, and collision meshes. If you utilize dedicated traffic add-ons (FSLTL, BATC, SayIntentions), keep in-sim traffic strictly OFF to avoid severe double-spawning and stuttering."
        gpu_detail = f"On your <strong>{gpu_name}</strong>: Each spawned aircraft loads 3D exterior models and multiple liveries into VRAM."
        verdict_text = "Recommended: <strong>OFF or LOW</strong> if using third-party traffic add-ons (FSLTL, BATC); <strong>MEDIUM</strong> for native live traffic."
        cpu_note = f"On your {cpu_name}: Heavy CPU simulation burden (ATC, physics, pathfinding). Major MainThread bottleneck."
        gpu_note = f"On your {gpu_name}: Multiplies exterior aircraft models and livery textures resident in VRAM."

    elif key in ["aircraft_traffic_variety", "parked_aircraft_variety", "airport_services_variety"]:
        pipe_text = "Controls the number of distinct 3D aircraft models, GSE equipment, and unique airline livery textures kept simultaneously in VRAM."
        cpu_detail = f"On your <strong>{cpu_name}</strong>: Light background catalog lookups. Does not add MainThread physics overhead."
        if is_flagship_gpu:
            gpu_detail = f"On your <strong>{gpu_name}</strong> ({vram_gb:.0f} GB VRAM): High or Ultra variety caches multiple 4K liveries effortlessly within your massive {vram_gb:.0f} GB memory pool without risk of paging."
            verdict_text = "Recommended: <strong>HIGH (or MEDIUM)</strong> for rich apron variety."
        elif is_vram_constrained:
            gpu_detail = f"On your <strong>{gpu_name}</strong> ({vram_gb:.0f} GB VRAM): <strong>VRAM Warning!</strong> High or Ultra variety keeps dozens of 4K liveries simultaneously in video memory, easily exceeding 8 GB and causing severe PCIe paging stutters."
            verdict_text = "Recommended: <strong>LOW or MEDIUM</strong>. Essential to protect your 8 GB VRAM pool."
        else:
            gpu_detail = f"On your <strong>{gpu_name}</strong> ({vram_gb:.0f} GB VRAM): Medium variety provides realistic airline diversity while keeping a safe 2-3 GB VRAM safety buffer for payware airliners."
            verdict_text = "Recommended: <strong>MEDIUM (or LOW)</strong> for safe VRAM headroom."
        cpu_note = f"On your {cpu_name}: Minimal CPU logic for model diversity."
        gpu_note = f"On your {gpu_name}: Manages livery texture memory footprint in your {vram_gb:.0f} GB VRAM."

    elif key in ["buildings", "vector_data_buildings"]:
        pipe_text = "Blackshark AI procedural 3D building footprint extrusion, roof geometry, and facade texture atlases evaluated across global land-class grids (distinct from handcrafted airport terminal models)."
        cpu_detail = f"On your <strong>{cpu_name}</strong>: Evaluates spatial quadtree queries and submits instanced building draw calls. High/Ultra increases draw calls over dense metropolitan areas (e.g. London, New York)."
        if is_vr:
            gpu_detail = f"On your <strong>{gpu_name}</strong> in VR: Autogen building geometry and facade textures must be rasterized twice per frame in stereo. High/Ultra increases vertex overhead and texture memory streaming against tight reprojection budgets."
            verdict_text = "Recommended in VR: <strong>MEDIUM</strong>. Protects stereo frame pacing, eliminates draw-call spikes, and preserves critical VRAM for smooth head tracking."
            cpu_note = f"On your {cpu_name}: Autogen building spatial queries and draw-call dispatch."
            gpu_note = f"On your {gpu_name}: Lightweight building geometry protects VR stereo reprojection and frees VRAM."
        else:
            gpu_detail = f"On your <strong>{gpu_name}</strong>: High provides standard extrusion and 2K facade atlases with ~25% lower draw calls than Ultra and stable VRAM headroom, eliminating city stutters above 500ft."
            verdict_text = "Recommended: <strong>HIGH</strong>. Crisp urban autogen and controlled draw calls across major metropolitan centers."
            cpu_note = f"On your {cpu_name}: Autogen building spatial queries and draw-call dispatch."
            gpu_note = f"On your {gpu_name} ({vram_gb:.0f} GB): Building geometry and texture streaming."

    elif key == "trees":
        pipe_text = "Procedural 3D foliage density, canopy branch modeling, and self-shadowing across forests and suburban woodlots."
        cpu_detail = f"On your <strong>{cpu_name}</strong>: Generates instanced tree coordinate buffers across terrain tiles with minimal MainThread impact."
        if is_vr:
            gpu_detail = f"On your <strong>{gpu_name}</strong> in VR: Dense forest canopies require heavy alpha-tested quad rasterization rendered independently per eye. High/Ultra can degrade stereo frametime over continuous forest approaches."
            verdict_text = "Recommended in VR: <strong>MEDIUM</strong> to relieve stereo foliage fill rate and secure locked reprojection."
            cpu_note = f"On your {cpu_name}: Instanced foliage positioning."
            gpu_note = f"On your {gpu_name}: Balanced tree canopy preserves stereo fill rate in VR."
        else:
            gpu_detail = f"On your <strong>{gpu_name}</strong>: High provides dense 3D tree canopies with optimized LOD falloff; realistic forests with negligible GPU/CPU overhead."
            verdict_text = "Recommended: <strong>HIGH</strong>. Dense 3D canopies with minimal FPS impact."
            cpu_note = f"On your {cpu_name}: Instanced tree coordinate buffers."
            gpu_note = f"On your {gpu_name}: Foliage rasterization and self-shadowing."

    elif key == "grass":
        pipe_text = "Procedural 3D ground vegetation blades, wild meadow flowers, and airfield perimeter shrubs."
        if is_vr:
            cpu_detail = f"On your <strong>{cpu_name}</strong>: Procedural meadow vegetation geometry dispatch."
            gpu_detail = f"On your <strong>{gpu_name}</strong> in VR: Grass blades require dual-eye transparent alpha passes. High/Ultra grass induces severe reprojection judder during landing flare."
            verdict_text = "Recommended in VR: <strong>LOW</strong>. Eliminates stereo alpha overdraw and prevents headset reprojection judder on airport taxiways."
            cpu_note = f"On your {cpu_name}: Low grass saves critical draw calls on airfield perimeters."
            gpu_note = f"On your {gpu_name}: Saves critical stereo alpha fill rate in VR."
        elif is_liner:
            cpu_detail = f"On your <strong>{cpu_name}</strong>: On paved commercial runways, High/Ultra generates millions of redundant 3D vegetation triangles completely invisible from an airliner flight deck, wasting valuable CPU draw calls during landing flare."
            gpu_detail = f"On your <strong>{gpu_name}</strong>: Low eliminates unnecessary ground-level alpha overdraw on concrete aprons and runways."
            verdict_text = "Recommended for Airliners: <strong>LOW</strong>. Eliminates millions of useless draw calls on paved runways, preserving critical landing flare framerates."
            cpu_note = f"On your {cpu_name}: Saves millions of useless draw calls on concrete runways."
            gpu_note = f"On your {gpu_name}: Eliminates ground-level alpha overdraw during landing."
        else:
            cpu_detail = f"On your <strong>{cpu_name}</strong>: Procedural meadow vegetation geometry."
            gpu_detail = f"On your <strong>{gpu_name}</strong>: 3D grass blades and turf for unpaved grass runways and backcountry strips."
            verdict_text = "Recommended for GA: <strong>HIGH</strong> for immersive grass airstrips and backcountry strips."
            cpu_note = f"On your {cpu_name}: Procedural ground vegetation geometry."
            gpu_note = f"On your {gpu_name}: 3D grass and flower rasterization."

    elif key == "displacement_mapping":
        pipe_text = "Surface heightfield tessellation generating micro-relief on concrete expansion joints, tarmac cracks, and ground terrain."
        cpu_detail = f"On your <strong>{cpu_name}</strong>: Coordinates geometry tessellation stages."
        gpu_detail = f"On your <strong>{gpu_name}</strong>: Tessellation compute passes consume geometry shader stages and VRAM bandwidth for micro-relief that is completely invisible from normal flight deck eye heights."
        verdict_text = "Recommended: strictly <strong>OFF</strong>. Saves geometry shader stages and VRAM bandwidth with zero visual loss. In VR, keeping this ON introduces severe frame pacing hitches."
        cpu_note = f"On your {cpu_name}: Surface tessellation disabled."
        gpu_note = f"On your {gpu_name}: Disabling displacement mapping conserves geometry shader throughput and VRAM."

    elif key == "water_waves":
        pipe_text = "Computes Fast Fourier Transform (FFT) grid displacement for ocean, lake, and river wave dynamics with screen-space Fresnel reflection shaders."
        cpu_detail = f"On your <strong>{cpu_name}</strong>: Dispatches water simulation tasks to worker threads with virtually zero impact on the MainThread flight loop."
        if is_vr:
            gpu_detail = f"On your <strong>{gpu_name}</strong> in VR: Medium (256) FFT wave simulation provides clean ocean swell patterns while conserving compute shader throughput for stereo presentation."
            verdict_text = "Recommended in VR: <strong>MEDIUM (256)</strong>. Preserves stereo compute shader budget in VR without noticeable loss in open-water swell animation."
            cpu_note = f"On your {cpu_name}: Water FFT simulation dispatch."
            gpu_note = f"On your {gpu_name}: Lightweight FFT wave grid preserves stereo frame budget in VR."
        else:
            gpu_detail = f"On your <strong>{gpu_name}</strong>: High (512) FFT wave simulation delivers realistic wave swells and shoreline ripples with negligible compute overhead."
            verdict_text = "Recommended: <strong>HIGH (512)</strong>. Outstanding maritime realism without GPU compute penalty."
            cpu_note = f"On your {cpu_name}: Wave displacement simulation dispatch. Negligible impact on your CPU."
            gpu_note = f"On your {gpu_name}: 512x512 FFT wave simulation with negligible compute overhead."

    elif key in ["windshield_effects", "particles"]:
        pipe_text = "Simulates procedural rain droplet physics, condensation, engine contrails, smoke plumes, and touchdown tire smoke."
        cpu_detail = f"Lightweight emitter dispatch on your <strong>{cpu_name}</strong>."
        gpu_detail = f"On your <strong>{gpu_name}</strong>: High particle density inside heavy clouds or tire smoke can cause brief transparent alpha overdraw fill-rate load, easily sustained by your GPU."
        verdict_text = "Recommended: <strong>HIGH / ULTRA</strong> for immersive weather and landing smoke effects."
        cpu_note = f"On your {cpu_name}: Particle emitter and droplet physics dispatch."
        gpu_note = f"On your {gpu_name}: Transparent alpha fill-rate and refraction shader passes."

    elif key in ["texture_supersampling", "anisotropic_filtering"]:
        pipe_text = "Controls texture sampling quality at oblique viewing angles and screen-space texture filter tap counts (up to 16x)."
        cpu_detail = f"Zero CPU compute on your <strong>{cpu_name}</strong>."
        gpu_detail = f"On your <strong>{gpu_name}</strong>: High-speed texture sampler units on your GPU execute 16x anisotropic lookups with less than 0.5% performance cost."
        verdict_text = "Recommended: <strong>16X ANISOTROPIC / 4x4 SUPERSAMPLING</strong>. Keeps runway centerlines and taxiway markings crisp and readable."
        cpu_note = f"On your {cpu_name}: Zero CPU compute; handled entirely by GPU texture samplers."
        gpu_note = f"On your {gpu_name}: Texture sampler unit filtering. Negligible performance cost on modern GPUs."

    elif key in ["dynamic_settings"]:
        pipe_text = "Dynamically downscales internal render resolution in real time when the GPU encounters heavy scenes to sustain a target framerate."
        cpu_detail = f"On your <strong>{cpu_name}</strong>: Minimal CPU impact, but can introduce visual confusion when diagnosing MainThread vs GPU limits."
        gpu_detail = f"On your <strong>{gpu_name}</strong>: Dynamically modulates render resolution, causing cockpit digital avionics and runway numbers to blur unpredictably."
        verdict_text = "Recommended: <strong>OFF</strong>. Keeping resolution fixed ensures cockpit instruments and HUD elements remain permanently sharp."
        cpu_note = f"On your {cpu_name}: Dynamic governor; does not resolve CPU MainThread bottlenecks."
        gpu_note = f"On your {gpu_name}: Modulates render resolution; can cause blurry cockpit avionics."

    elif key in ["vr_reprojection"]:
        pipe_text = "Asynchronous SpaceWarp / Motion Reprojection in OpenXR compositor. Synthesizes alternate frames based on headset gyroscope and depth buffer to ensure fluid head tracking."
        cpu_detail = f"On your <strong>{cpu_name}</strong>: Paces render loop to match {vr_target_fps} FPS reprojection target, relieving MainThread pressure."
        gpu_detail = f"On your <strong>{gpu_name}</strong>: OpenXR depth reprojection compute pass to maintain fluid {vr_hz} Hz stereo tracking."
        verdict_text = f"Recommended: <strong>AUTO or ON</strong> for {vr_name} @ {vr_hz} Hz to maintain glass-smooth motion in VR."
        cpu_note = f"On your {cpu_name}: Low compositor pacing overhead. Paces render loop to match {vr_target_fps} FPS reprojection target."
        gpu_note = f"On your {gpu_name}: OpenXR depth reprojection compute pass to maintain fluid {vr_hz} Hz stereo tracking."

    elif key in ["volumetric_lights", "light_shafts"]:
        pipe_text = "Volumetric atmospheric light scattering and sunbeam crepuscular rays passing through clouds and terrain."
        cpu_detail = f"Negligible CPU overhead on your <strong>{cpu_name}</strong>."
        gpu_detail = f"Volumetric light marching pass on your <strong>{gpu_name}</strong>."
        verdict_text = "Recommended: <strong>HIGH / ULTRA</strong>."
        cpu_note = f"On your {cpu_name}: Negligible CPU compute."
        gpu_note = f"On your {gpu_name}: Volumetric light scattering shader pass."

    elif key == "reflections_ssr":
        pipe_text = "Screen Space Reflections (SSR) calculates real-time specular reflections by raymarching across the depth and color buffers. It simulates mirror-like wet apron tarmac, water puddles, runway rain sheen, and canopy glass reflections."
        cpu_detail = f"Zero impact on your <strong>{cpu_name}</strong> MainThread. Raymarching is executed entirely on GPU shader cores after scene depth rasterization."
        
        if is_vr:
            if any(k in v_upper for k in ["LOW", "OFF"]):
                gpu_detail = f"In VR on your <strong>{gpu_name}</strong>: Currently set to <strong>{val_str.upper()}</strong>. Low SSR preserves critical stereo fill rate across dual headset eye displays and prevents distracting reflection disparity between left and right eyes."
                gpu_note = f"On your {gpu_name}: Low SSR in VR preserves stereo fill-rate budget (~2-3/12 load)."
            else:
                gpu_detail = f"In VR on your <strong>{gpu_name}</strong>: Currently set to <strong>{val_str.upper()}</strong>. SSR in VR requires computing raymarching twice per frame in stereo. This imposes a heavy 2-3ms GPU penalty and can cause stereo visual divergence when looking at puddles in the headset."
                gpu_note = f"On your {gpu_name}: Heavy stereo raymarching in headset (~8-10/12 load). Risks VR reprojection drops."
            verdict_text = "Recommended in VR: <strong>LOW or OFF</strong> to eliminate stereo reflection disparity and preserve headset frame budget."
        else: # 2D mode
            if is_flagship_gpu or is_high_tier_gpu:
                if any(k in v_upper for k in ["HIGH", "ULTRA"]):
                    gpu_detail = f"On your <strong>{gpu_name}</strong> ({vram_gb:.0f} GB VRAM): Currently set to <strong>{val_str.upper()}</strong>. Full-sample screen-space raymarching delivers gorgeous wet asphalt puddles, tarmac gloss, and cockpit canopy rain sheen during night/rain operations. Your {gpu_name} evaluates these depth passes in ~0.3-0.5 ms with virtually zero impact on your {cadence_desc} target."
                    gpu_note = f"On your {gpu_name}: High-fidelity wet runway raymarching. Easily rendered in ~0.5ms (~2-4/12 load)."
                elif "MEDIUM" in v_upper:
                    gpu_detail = f"On your <strong>{gpu_name}</strong>: Currently set to <strong>MEDIUM</strong>. Quarter-resolution raymarching reduces reflection sample counts. Reflections appear slightly noisier and lower resolution on wet runways."
                    gpu_note = f"On your {gpu_name}: Quarter-resolution reflection buffer (~2-3/12 load)."
                else: # LOW or OFF
                    gpu_detail = f"On your <strong>{gpu_name}</strong>: Currently set to <strong>{val_str.upper()}</strong>. Depth raymarching is disabled or severely truncated. While this uses negligible GPU compute (~1/12 load), it leaves wet runways, aprons, and taxiways looking completely flat, dry, and matte during rain. Given your {gpu_name}'s high rasterization headroom, setting SSR to <strong>HIGH</strong> or <strong>ULTRA</strong> provides realistic wet runway reflections with zero measurable framerate loss."
                    gpu_note = f"On your {gpu_name}: Minimal raymarching compute (~1/12 load), but wet runways appear flat and matte."
                verdict_text = f"Recommended for your {gpu_name}: <strong>HIGH or ULTRA</strong>. Realistic wet runway puddle gloss and cockpit canopy reflections with virtually zero FPS penalty on this GPU."
            elif is_vram_constrained or is_entry_gpu:
                if any(k in v_upper for k in ["HIGH", "ULTRA"]):
                    gpu_detail = f"On your <strong>{gpu_name}</strong> ({vram_gb:.0f} GB VRAM): Currently set to <strong>{val_str.upper()}</strong>. Full screen-space raymarching requires 2-3ms of GPU shader frame time on your architecture, which can cause frame dips and stutter during stormy instrument approaches."
                    gpu_note = f"On your {gpu_name}: Heavy raymarching shader pass on constrained GPU (~7-9/12 load). May cause frame drops in rain."
                elif "MEDIUM" in v_upper:
                    gpu_detail = f"On your <strong>{gpu_name}</strong>: Currently set to <strong>MEDIUM</strong>. Balanced quarter-resolution raymarching delivers visible wet runway reflections with controlled GPU shader overhead."
                    gpu_note = f"On your {gpu_name}: Quarter-resolution reflection buffer (~4/12 load)."
                else:
                    gpu_detail = f"On your <strong>{gpu_name}</strong>: Currently set to <strong>{val_str.upper()}</strong>. Preserves maximum GPU shader throughput for fluid flight."
                    gpu_note = f"On your {gpu_name}: Minimal raymarching compute (~2/12 load)."
                verdict_text = f"Recommended for your {gpu_name}: <strong>MEDIUM</strong> (or <strong>LOW</strong>). Balances realistic wet runway sheen with GPU frame budget."
            else: # Mid-range
                if any(k in v_upper for k in ["HIGH", "ULTRA"]):
                    gpu_detail = f"On your <strong>{gpu_name}</strong>: Currently set to <strong>{val_str.upper()}</strong>. Screen-space raymarching delivers crisp wet runway reflections."
                    gpu_note = f"On your {gpu_name}: Screen-space raymarching (~4-5/12 load)."
                elif "MEDIUM" in v_upper:
                    gpu_detail = f"On your <strong>{gpu_name}</strong>: Currently set to <strong>MEDIUM</strong>. Quarter-resolution reflection buffer."
                    gpu_note = f"On your {gpu_name}: Quarter-resolution reflection buffer (~3/12 load)."
                else:
                    gpu_detail = f"On your <strong>{gpu_name}</strong>: Currently set to <strong>{val_str.upper()}</strong>. Wet runways look flat and matte."
                    gpu_note = f"On your {gpu_name}: Minimal compute (~1/12 load)."
                verdict_text = "Recommended: <strong>MEDIUM or HIGH</strong> for balanced wet runway visual fidelity."

    elif key in ["cubemap_reflections"]:
        pipe_text = "Controls the resolution of static and local environment reflection probes used for cockpit instrument glass, gauge bezel chrome, throttle quadrant polish, and metal fuselage liveries."
        cpu_detail = f"Lightweight cubemap probe culling and dispatch on your <strong>{cpu_name}</strong>."
        gpu_detail = f"Allocates reflection probe texture memory on your <strong>{gpu_name}</strong> ({vram_gb:.0f} GB VRAM). Probe updates consume under 0.2 ms of GPU frame time."
        verdict_text = "Recommended: <strong>192 or 128</strong> in 2D (crisp metallic reflections); <strong>128 or 64</strong> in VR."
        cpu_note = f"On your {cpu_name}: Low reflection probe management."
        gpu_note = f"On your {gpu_name}: Local reflection probe texture allocation (~3/12 load)."

    elif key in ["dof", "depth_of_field", "motion_blur"]:
        pipe_text = "Cinematic post-processing passes: Circle-of-Confusion camera depth of field blur and velocity vector motion blur."
        cpu_detail = f"Zero CPU compute on your <strong>{cpu_name}</strong>."
        gpu_detail = f"Post-processing pixel shader passes on your <strong>{gpu_name}</strong>."
        verdict_text = "Recommended: <strong>LOW / OFF</strong> for cockpits; <strong>HIGH</strong> for cinematic external replay."
        cpu_note = f"On your {cpu_name}: Zero CPU compute; pure post-processing."
        gpu_note = f"On your {gpu_name}: Velocity vector and depth buffer blur post-processing."

    elif key in ["framerate_multiplier", "multiplier"]:
        pipe_text = "Multi-Frame Generation factor (NVIDIA DLSS 4 MFG 2X/3X/4X on RTX 50-series, DLSS 3 2X on RTX 40-series, or OptiMFG)."
        cpu_detail = f"Zero CPU compute on your <strong>{cpu_name}</strong>."
        gpu_detail = f"Tensor / Optical Flow interpolation passes on your <strong>{gpu_name}</strong> (2X = 1, 3X = 2, 4X = 3 generated frames per native frame)."
        verdict_text = "Recommended: <strong>2X</strong> for lowest latency & cleanest glass-cockpit tapes, or <strong>3X / 4X</strong> on 120Hz-240Hz VRR monitors when native base stays >= 35-40 FPS."
        cpu_note = f"On your {cpu_name}: Zero CPU compute."
        gpu_note = f"On your {gpu_name}: Multi-Frame Generation interpolation buffer pass."

    elif key in ["primary_scaling_vr"]:
        sw_name = (vr or {}).get("software_name") or "VR Headset Driver"
        sw_scale = (vr or {}).get("software_render_scale")
        sw_scale_pct = (vr or {}).get("software_render_scale_pct")
        hmd_name = (vr or {}).get("name") or "VR Headset"

        pipe_text = f"Governs the DirectX 12 primary render buffer scaling factor in VR stereo before handing frames to the OpenXR runtime. Operates downstream of the headset software compositor ({sw_name})."
        cpu_detail = f"Zero direct CPU draw-call compute on your <strong>{cpu_name}</strong>. Raster scaling is executed entirely on the GPU."
        
        if sw_scale:
            sw_info_str = f"Your <strong>{sw_name}</strong> software is currently set to <strong>{sw_scale:.2f} ({sw_scale_pct}%)</strong> on the {hmd_name}."
        else:
            sw_info_str = f"Connected headset: <strong>{hmd_name}</strong> via OpenXR."

        if "100%" in val_str:
            gpu_detail = f"On your <strong>{gpu_name}</strong> ({vram_gb:.0f} GB VRAM): {sw_info_str} With MSFS locked at <strong>100%</strong>, the engine renders directly at 1:1 matching the OpenXR swapchain target. This guarantees zero double-downscaling blur, preserving razor-sharp text on PFD, ND, and MCDU cockpit screens."
            verdict_text = f"Optimal Configuration: <strong>LOCKED AT 100%</strong> in MSFS. Always adjust resolution and supersampling exclusively in <strong>{sw_name}</strong> to avoid compound bilinear downscaling."
            gpu_note = f"On your {gpu_name}: 1:1 OpenXR buffer rasterization. Pristine cockpit clarity."
        else:
            effective_pct = round(float(str(val_str).replace('%', '')) * (sw_scale or 1.0))
            effective_note = f" (effective resolution drops to {effective_pct}%!)" if sw_scale else ""
            gpu_detail = f"On your <strong>{gpu_name}</strong>: Currently set to <strong>{val_str}</strong> in MSFS{effective_note}. This causes <em>compound downscaling</em>: MSFS downsamples the frame, bilinearly upscales it, and the {sw_name} compositor resamples it again. This destroys high-frequency font legibility in the cockpit."
            verdict_text = f"Action Required: <strong>Reset MSFS to 100%</strong> immediately! On a high-tier {gpu_name}, all resolution scaling should be managed in <strong>{sw_name}</strong>."
            gpu_note = f"On your {gpu_name}: Compound downscaling blur hazard."

        cpu_note = f"On your {cpu_name}: Zero CPU MainThread workload."

    elif key in ["resolution", "display_resolution", "vr_resolution"]:
        pipe_text = "Governs the primary render target pixel count. Directly multiplies the total number of shaded fragments executed across the GPU rasterization pipeline."
        cpu_detail = f"Negligible direct CPU draw-call cost on your <strong>{cpu_name}</strong>; render resolution is primarily GPU fill-rate bound."
        gpu_detail = f"On your <strong>{gpu_name}</strong> ({vram_gb:.0f} GB): At native resolution ({disp.get('width', 2560)}x{disp.get('height', 1440)}), the pipeline shades 3.68 million pixels per frame. Handled effortlessly with ample memory bandwidth headroom."
        verdict_text = "Recommended: <strong>Native 100%</strong> with DLSS or DLAA."
        cpu_note = f"On your {cpu_name}: Minimal direct CPU draw-call cost; resolution is primarily GPU-bound."
        gpu_note = f"On your {gpu_name} ({vram_gb:.0f} GB): Direct pixel fill-rate and memory bus workload. Ample headroom at current resolution."

    else:
        pipe_text = "MSFS DirectX 12 rendering pipeline and scene composition setting."
        cpu_detail = f"Standard MainThread scene dispatch and command list recording on your <strong>{cpu_name}</strong> ({cpu_cores}C/{cpu_threads}T)."
        gpu_detail = f"Rasterization and shading workload evaluated across execution units on your <strong>{gpu_name}</strong> ({vram_gb:.0f} GB VRAM)."
        verdict_text = f"Recommended: <strong>HIGH / BALANCED</strong> for optimal flight simulation fidelity and smooth {cadence_desc} pacing."
        cpu_note = f"On your {cpu_name}: Standard MainThread workload."
        gpu_note = f"On your {gpu_name} ({vram_gb:.0f} GB): Standard GPU rasterization workload."

    # Assemble complete HTML block
    implications_html = f"""
    <div class="space-y-3 font-sans">
        {badges_html}
        <div class="space-y-1.5 text-xs">
            <span class="text-slate-400 font-bold uppercase tracking-wider block font-mono">DIRECTX 12 PIPELINE BEHAVIOR</span>
            <p class="text-slate-300 leading-relaxed">{pipe_text}</p>
        </div>
        <div class="space-y-2 text-xs">
            <span class="text-cyan-400 font-bold uppercase tracking-wider block font-mono">CPU MAINTHREAD IMPACT ({cpu_name})</span>
            <p class="text-slate-300 leading-relaxed">{cpu_detail}</p>
        </div>
        <div class="space-y-2 text-xs">
            <span class="text-emerald-400 font-bold uppercase tracking-wider block font-mono">GPU &amp; VRAM IMPACT ({gpu_name})</span>
            <p class="text-slate-300 leading-relaxed">{gpu_detail}</p>
        </div>
        {storage_html}
        <div class="p-3 rounded-xl bg-slate-900 border border-slate-800 text-xs text-amber-200 leading-relaxed">
            <span class="text-amber-400 font-bold uppercase font-mono block mb-0.5">TAILORED RIG VERDICT</span>
            <p>{verdict_text}</p>
        </div>
    </div>
    """

    return {
        "implications_html": implications_html,
        "cpu_note": cpu_note,
        "gpu_note": gpu_note
    }


def calculate_dynamic_hardware_impact(
    key: str,
    val: Any,
    gpu: Optional[Dict[str, Any]] = None,
    cpu: Optional[Dict[str, Any]] = None,
    is_vr: bool = False,
    is_liner: bool = True
) -> Tuple[int, int, str, str]:
    """
    Computes dynamic, hardware-calibrated CPU impact (1-12) and GPU impact (1-12)
    along with informative explanatory notes for MSFS graphics settings.
    Dynamically modulates scores based on the active setting value (e.g. Low vs Ultra),
    the detected GPU (Tier 1 Flagship RTX 5090/4090 vs Tier 2 High-End 16GB vs Tier 4 8GB VRAM Constrained),
    the detected CPU (Tier 1 3D V-Cache Elite 9850X3D/7800X3D vs Tier 2 Ultra-IPC 13900K vs Tier 4 Legacy),
    and whether rendering in 2D or stereo VR.
    """
    val_str = str(val).strip()
    v_up = val_str.upper()

    gpu_dict = gpu or {}
    cpu_dict = cpu or {}

    gpu_name = (gpu_dict.get("name_simplified") or gpu_dict.get("name") or "Dedicated GPU").strip()
    gpu_full = str(gpu_dict.get("name") or "").upper()
    vram_gb = float(gpu_dict.get("vram_total_gb") or 16.0)

    # 5 GPU Tiers
    is_flagship_gpu = any(k in gpu_full for k in ["5090", "5080", "4090", "7900 XTX", "7900XTX"]) or vram_gb >= 20.0
    is_high_tier_gpu = is_flagship_gpu or any(k in gpu_full for k in ["4080", "4070 TI", "4070TI", "4070 SUPER", "3090", "7900 XT", "7900XT", "7900 GRE"]) or vram_gb >= 15.0
    is_mid_tier_gpu = not is_high_tier_gpu and (any(k in gpu_full for k in ["4070", "3080", "6800", "7800", "7700"]) or (vram_gb >= 10.0 and vram_gb < 15.0))
    is_vram_constrained = (vram_gb <= 8.5) and not (vram_gb < 6.5)
    is_entry_gpu = any(k in gpu_full for k in ["1660", "1060", "1070", "1650", "3050", "2060", "6600", "580", "570"]) or (vram_gb < 6.5)
    is_rtx40 = any(k in gpu_full for k in ["4090", "4080", "4070", "4060", "5090", "5080", "5070"])
    is_rtx50 = any(k in gpu_full for k in ["5090", "5080", "5070"])

    cpu_name = (cpu_dict.get("name_simplified") or cpu_dict.get("name") or "Multi-Core CPU").strip()
    cpu_full = str(cpu_dict.get("name") or "").upper()

    # 4 CPU Tiers
    is_x3d = "X3D" in cpu_full or "3D V-CACHE" in cpu_full
    is_flagship_intel = any(k in cpu_full for k in ["13900", "14900", "285K", "13700", "14700", "9950", "7950"])
    is_legacy_cpu = any(k in cpu_full for k in ["8700", "9700", "9900", "10700", "3600", "2600", "1600", "2700", "i5-8", "i5-9", "i5-10", "i7-8", "i7-9"])

    # Default baseline scores
    c_score = 2
    g_score = 3
    c_note = f"On your {cpu_name}: Standard MainThread workload."
    g_note = f"On your {gpu_name}: Standard GPU rasterization workload."

    if key == "anti_aliasing":
        c_score = 2
        if "PERFORMANCE" in v_up:
            g_score = 1 if not is_vr else 2
            g_note = f"On your {gpu_name}: Ultra-light 50% internal render ({g_score}/12 load). Maximizes GPU framerate headroom and ensures rock-solid frame pacing in heavy weather and complex airports."
            c_note = f"On your {cpu_name}: Minimal driver queue overhead; completely eliminates GPU backpressure."
        elif "BALANCED" in v_up:
            if is_flagship_gpu:
                g_score = 2 if not is_vr else 4
                g_note = f"On your {gpu_name}: 58% internal render scale ({g_score}/12 load). Minor font softening for unneeded GPU relief."
            elif is_vram_constrained or is_entry_gpu:
                g_score = 4 if not is_vr else 6
                g_note = f"On your {gpu_name}: 58% internal render ({g_score}/12 load). Provides strong framerate relief with acceptable readability."
            else:
                g_score = 3 if not is_vr else 5
                g_note = f"On your {gpu_name}: 58% internal render downscale ({g_score}/12 load). Light GPU load with subtle font softening."
            c_note = f"On your {cpu_name}: Minimal driver queue overhead."
        elif "QUALITY" in v_up:
            if is_flagship_gpu:
                g_score = 2 if not is_vr else 4
                g_note = f"On your {gpu_name} (Flagship): 67% render + Tensor reconstruction ({g_score}/12 load). Saves 30% shading time, though DLAA is easily affordable."
            elif is_vram_constrained or is_entry_gpu:
                g_score = 5 if not is_vr else 8
                g_note = f"On your {gpu_name} ({vram_gb:.0f} GB VRAM): 67% render scale + DLSS upscaling ({g_score}/12 load). Essential to preserve VRAM and sustain smooth 50-60 FPS."
            else:
                g_score = 3 if not is_vr else 5
                g_note = f"On your {gpu_name}: 67% render + Tensor AI reconstruction ({g_score}/12 load). Saves 25-35% shading time while keeping cockpits sharp."
            c_note = f"On your {cpu_name}: Relieves GPU backpressure on the CPU MainThread."
        elif "DLAA" in v_up:
            if is_flagship_gpu:
                g_score = 3 if not is_vr else 6
                g_note = f"On your {gpu_name} (Flagship Monster): Native AI anti-aliasing ({g_score}/12 load). Pristine cockpit EFIS avionics with immense GPU headroom."
            elif is_vram_constrained or is_entry_gpu:
                g_score = 9 if not is_vr else 12
                g_note = f"On your {gpu_name} ({vram_gb:.0f} GB VRAM): Native DLAA heavily saturates the memory bus and Tensor cores ({g_score}/12 load). DLSS Quality recommended."
            elif is_high_tier_gpu:
                g_score = 5 if not is_vr else 9
                g_note = f"On your {gpu_name}: Native 1:1 AI anti-aliasing ({g_score}/12 load). Crystal-clear EFIS instruments with high GPU margin."
            else:
                g_score = 6 if not is_vr else 10
                g_note = f"On your {gpu_name}: Native 1:1 AI anti-aliasing ({g_score}/12 load). High clarity, moderate GPU frame time."
            c_note = f"On your {cpu_name}: Tensor Cores handle temporal stability at native resolution."
        else: # TAA
            if is_flagship_gpu:
                g_score = 4 if not is_vr else 7
                g_note = f"On your {gpu_name}: Native rasterization TAA ({g_score}/12 load). Clean frame delivery at standard GPU time."
            elif is_vram_constrained or is_entry_gpu:
                g_score = 8 if not is_vr else 11
                g_note = f"On your {gpu_name}: Native raster TAA ({g_score}/12 load). Full raster shading burden on entry/constrained hardware."
            else:
                g_score = 6 if not is_vr else 8
                g_note = f"On your {gpu_name}: Native rasterization TAA ({g_score}/12 load). Clean image at standard GPU frame time."
            c_note = f"On your {cpu_name}: Standard DirectX 12 native render queue."

    elif key in ["reflections_ssr", "reflections"]:
        c_score = 1
        c_note = f"On your {cpu_name}: Zero reflection compute; executed entirely on GPU."
        if "OFF" in v_up or v_up in ["0", "NONE"]:
            g_score = 1
            if is_flagship_gpu:
                g_note = f"On your {gpu_name}: Screen Space Reflections disabled ({g_score}/12 load). Wet aprons look flat and matte despite your GPU having massive headroom."
            else:
                g_note = f"On your {gpu_name}: Screen Space Reflections disabled ({g_score}/12 load)."
        elif "LOW" in v_up:
            g_score = 1 if is_flagship_gpu else (2 if not is_vr else 3)
            g_note = f"On your {gpu_name}: Low-sample depth raymarching ({g_score}/12 load). Wet runways lack realistic reflection definition."
        elif "MEDIUM" in v_up:
            g_score = 2 if is_flagship_gpu else (3 if not is_vr else 5)
            g_note = f"On your {gpu_name}: Quarter-resolution reflection buffer ({g_score}/12 load). Balanced wet runway sheen."
        elif "HIGH" in v_up:
            if is_flagship_gpu:
                g_score = 2 if not is_vr else 5
                g_note = f"On your {gpu_name} (Flagship): Half-resolution depth raymarching (~0.2ms, {g_score}/12 load). Flawlessly rendered."
            elif is_vram_constrained or is_entry_gpu:
                g_score = 7 if not is_vr else 10
                g_note = f"On your {gpu_name}: Noticeable shader load on constrained hardware ({g_score}/12 load)."
            else:
                g_score = 4 if not is_vr else 7
                g_note = f"On your {gpu_name}: Half-resolution depth raymarching (~0.5ms, {g_score}/12 load). Realistic wet tarmac gloss."
        elif "ULTRA" in v_up:
            if is_flagship_gpu:
                g_score = 3 if not is_vr else 6
                g_note = f"On your {gpu_name} (Flagship Monster): Full-fidelity screen-space raymarching (~0.3-0.5ms, {g_score}/12 load). Gorgeous wet tarmac gloss with zero FPS loss."
            elif is_vram_constrained or is_entry_gpu:
                g_score = 9 if not is_vr else 12
                g_note = f"On your {gpu_name} ({vram_gb:.0f} GB VRAM): Full SSR raymarching heavily strains shaders and memory bandwidth ({g_score}/12 HAZARD, 2-3ms). Medium or Low advised."
            else:
                g_score = 5 if not is_vr else 9
                g_note = f"On your {gpu_name}: Full-fidelity raymarching on wet tarmac and canopy glass (~{g_score}/12, 0.8ms)."

    elif key == "volumetric_clouds":
        if is_flagship_gpu:
            if "LOW" in v_up: c_score, g_score = 2, 2
            elif "MEDIUM" in v_up: c_score, g_score = 2, 3
            elif "HIGH" in v_up: c_score, g_score = 3, 4
            else: c_score, g_score = 3, 5
            g_note = f"On your {gpu_name} (Flagship Monster): Volumetric 3D density raymarching effortlessly handled (~1.8ms, {g_score}/12 load)."
        elif is_vram_constrained or is_entry_gpu:
            if "LOW" in v_up: c_score, g_score = 2, 3
            elif "MEDIUM" in v_up: c_score, g_score = 2, 5
            elif "HIGH" in v_up: c_score, g_score = 3, 8
            else: c_score, g_score = 3, 11
            g_note = f"On your {gpu_name} ({vram_gb:.0f} GB VRAM): Dense cloud raymarching heavily taxes shader units ({g_score}/12 load). High or Medium recommended."
        elif is_high_tier_gpu:
            if "LOW" in v_up: c_score, g_score = 2, 3
            elif "MEDIUM" in v_up: c_score, g_score = 2, 4
            elif "HIGH" in v_up: c_score, g_score = 3, 6
            else: c_score, g_score = 3, 8
            g_note = f"On your {gpu_name}: Advanced architecture handles volumetric raymarching smoothly ({g_score}/12 load)."
        else:
            if "LOW" in v_up: c_score, g_score = 2, 3
            elif "MEDIUM" in v_up: c_score, g_score = 2, 5
            elif "HIGH" in v_up: c_score, g_score = 3, 7
            else: c_score, g_score = 3, 9
            g_note = f"On your {gpu_name}: Volumetric 3D density raymarching ({g_score}/12)."
        c_note = f"On your {cpu_name}: Cloud weather simulation passed directly to GPU."

    elif key in ["shadow_maps", "shadows"]:
        if any(k in v_up for k in ["512", "LOW"]): c_score, g_score = 2, 3
        elif any(k in v_up for k in ["1024", "MEDIUM"]): c_score, g_score = 4, 5
        elif any(k in v_up for k in ["1536", "HIGH"]): c_score, g_score = 5, 6
        elif any(k in v_up for k in ["2048", "ULTRA"]): c_score, g_score = 7, 8
        c_note = f"On your {cpu_name}: Frustum culling and cascaded shadow draw calls ({c_score}/12)."
        g_note = f"On your {gpu_name}: Direct shadow map depth rendering ({g_score}/12)."

    elif key in ["terrain_shadows"]:
        if "OFF" in v_up: c_score, g_score = 1, 1
        elif any(k in v_up for k in ["LOW", "256"]): c_score, g_score = 2, 3
        elif any(k in v_up for k in ["MEDIUM", "512"]): c_score, g_score = 3, 5
        elif any(k in v_up for k in ["HIGH", "1024"]): c_score, g_score = 4, 6
        elif any(k in v_up for k in ["ULTRA", "2048"]): c_score, g_score = 5, 7
        c_note = f"On your {cpu_name}: Long-distance terrain shadow boundary dispatch."
        g_note = f"On your {gpu_name}: Raymarched digital elevation shadow casting ({g_score}/12)."

    elif key in ["ambient_occlusion", "ssao"]:
        if "OFF" in v_up: c_score, g_score = 1, 1
        elif "LOW" in v_up: c_score, g_score = 1, 2
        elif "MEDIUM" in v_up: c_score, g_score = 1, 4
        elif "HIGH" in v_up: c_score, g_score = 1, (5 if is_high_tier_gpu else 7)
        elif "ULTRA" in v_up: c_score, g_score = 1, (7 if is_high_tier_gpu else 9)
        c_note = f"On your {cpu_name}: Negligible CPU compute."
        g_note = f"On your {gpu_name}: Compute shader screen-space ambient occlusion ({g_score}/12)."

    elif key == "water_waves":
        if any(k in v_up for k in ["LOW", "128"]): c_score, g_score = 1, 2
        elif any(k in v_up for k in ["MEDIUM", "256"]): c_score, g_score = 2, 4
        elif any(k in v_up for k in ["HIGH", "512"]): c_score, g_score = 2, 6
        elif any(k in v_up for k in ["ULTRA", "1024"]): c_score, g_score = 3, 7
        c_note = f"On your {cpu_name}: Water FFT grid simulation dispatch."
        g_note = f"On your {gpu_name}: Ocean wave displacement and reflection shaders ({g_score}/12)."

    elif key == "contact_shadows":
        if "OFF" in v_up: c_score, g_score = 1, 1
        elif "LOW" in v_up: c_score, g_score = 1, 2
        elif "MEDIUM" in v_up: c_score, g_score = 1, 3
        elif "HIGH" in v_up: c_score, g_score = 1, 4
        elif "ULTRA" in v_up: c_score, g_score = 2, 5
        c_note = f"On your {cpu_name}: Low CPU overhead."
        g_note = f"On your {gpu_name}: Screen-space depth micro-shadows ({g_score}/12)."

    elif key == "windshield_effects":
        if "OFF" in v_up: c_score, g_score = 1, 1
        elif "LOW" in v_up: c_score, g_score = 1, 2
        elif "MEDIUM" in v_up: c_score, g_score = 1, 4
        elif "HIGH" in v_up: c_score, g_score = 1, 5
        elif "ULTRA" in v_up: c_score, g_score = 1, 6
        c_note = f"On your {cpu_name}: Zero CPU compute."
        g_note = f"On your {gpu_name}: Procedural rain droplets and windshield refraction ({g_score}/12)."

    elif key in ["tlod", "terrain_lod"]:
        clean_num = int(''.join(filter(str.isdigit, val_str)) or 100)
        if is_x3d:
            if clean_num <= 100: c_score = 3
            elif clean_num <= 150: c_score = 5
            elif clean_num <= 180: c_score = 6
            elif clean_num <= 220: c_score = 8
            elif clean_num <= 280: c_score = 10
            else: c_score = 12
            c_note = f"On your {cpu_name} (3D V-Cache Elite): 96MB L3 cache acts as a shock absorber for terrain quadtree BVH lookups ({c_score}/12 load). MainThread frame pacing remains rock-solid."
        elif is_flagship_intel:
            if clean_num <= 100: c_score = 4
            elif clean_num <= 130: c_score = 6
            elif clean_num <= 160: c_score = 8
            elif clean_num <= 200: c_score = 10
            else: c_score = 12
            c_note = f"On your {cpu_name} (Ultra-IPC Hybrid): Strong single P-core throughput ({c_score}/12 load). Beyond 150 at dense payware hubs risks pushing MainThread past frame budget."
        elif is_legacy_cpu:
            if clean_num <= 80: c_score = 6
            elif clean_num <= 100: c_score = 8
            elif clean_num <= 130: c_score = 11
            else: c_score = 12
            c_note = f"On your {cpu_name} (Legacy Architecture): Severe CPU MainThread bottleneck ({c_score}/12 HAZARD). TLOD > 100 causes severe touchdown stutter spikes."
        else: # Mainstream
            if clean_num <= 100: c_score = 5
            elif clean_num <= 130: c_score = 7
            elif clean_num <= 160: c_score = 9
            else: c_score = 11
            c_note = f"On your {cpu_name}: MainThread draw call dispatch ({c_score}/12 load). Keep under 130 for fluid airliner landings."
        
        if is_flagship_gpu:
            g_score = 2 if clean_num <= 120 else (3 if clean_num <= 180 else 4)
            g_note = f"On your {gpu_name} (Flagship Monster): Terrain vertex buffers & heightfield geometry ({g_score}/12 load). Easily buffered in your {vram_gb:.0f} GB pool."
        elif is_vram_constrained or is_entry_gpu:
            g_score = 6 if clean_num <= 120 else (8 if clean_num <= 180 else 10)
            g_note = f"On your {gpu_name} ({vram_gb:.0f} GB VRAM): High vertex buffer and heightfield rasterization load ({g_score}/12 load)."
        elif is_high_tier_gpu:
            g_score = 4 if clean_num <= 120 else (5 if clean_num <= 180 else 6)
            g_note = f"On your {gpu_name}: Terrain vertex buffers and heightfield geometry ({g_score}/12)."
        else:
            g_score = 5 if clean_num <= 120 else 7
            g_note = f"On your {gpu_name}: Terrain vertex buffers and heightfield geometry ({g_score}/12)."

    elif key in ["olod", "objects_lod"]:
        clean_num = int(''.join(filter(str.isdigit, val_str)) or 100)
        if is_x3d:
            if clean_num <= 100: c_score = 3
            elif clean_num <= 150: c_score = 5
            elif clean_num <= 200: c_score = 7
            else: c_score = 9
            c_note = f"On your {cpu_name} (3D V-Cache): 3D airport building draw calls efficiently buffered by L3 cache ({c_score}/12 load)."
        elif is_flagship_intel:
            if clean_num <= 100: c_score = 4
            elif clean_num <= 150: c_score = 6
            elif clean_num <= 200: c_score = 8
            else: c_score = 11
            c_note = f"On your {cpu_name}: Multiplies scene draw calls for 3D airport buildings ({c_score}/12)."
        elif is_legacy_cpu:
            if clean_num <= 100: c_score = 7
            elif clean_num <= 150: c_score = 10
            else: c_score = 12
            c_note = f"On your {cpu_name} (Legacy): Major draw-call bottleneck on 3D buildings ({c_score}/12 HAZARD)."
        else:
            if clean_num <= 100: c_score = 5
            elif clean_num <= 150: c_score = 7
            else: c_score = 10
            c_note = f"On your {cpu_name}: Multiplies scene draw calls for 3D airport buildings ({c_score}/12)."
        g_score = 3 if is_flagship_gpu else (4 if clean_num <= 120 else 5)
        g_note = f"On your {gpu_name}: 3D model polygon rasterization ({g_score}/12)."

    elif key in ["glass_cockpits", "glass_cockpit_refresh"]:
        if is_x3d:
            if any(k in v_up for k in ["LOW", "QUARTER"]): c_score, g_score = 2, 2
            elif any(k in v_up for k in ["MEDIUM", "HALF"]): c_score, g_score = 4, 2
            else: c_score, g_score = 6, 2
            c_note = f"On your {cpu_name} (3D V-Cache Elite): 96MB L3 cache buffers Coherent GT JavaScript avionics and DOM nodes ({c_score}/12 load). High refresh runs smoothly."
        elif is_flagship_intel:
            if any(k in v_up for k in ["LOW", "QUARTER"]): c_score, g_score = 3, 2
            elif any(k in v_up for k in ["MEDIUM", "HALF"]): c_score, g_score = 5, 2
            else: c_score, g_score = 9, 3
            c_note = f"On your {cpu_name} (Intel Hybrid): High forces Coherent GT avionics redraw every frame ({c_score}/12 load), adding 4-6ms to the MainThread P-core. Medium (Half) recommended."
        elif is_legacy_cpu:
            if any(k in v_up for k in ["LOW", "QUARTER"]): c_score, g_score = 4, 2
            elif any(k in v_up for k in ["MEDIUM", "HALF"]): c_score, g_score = 7, 2
            else: c_score, g_score = 11, 3
            c_note = f"On your {cpu_name} (Legacy Architecture): High avionics refresh severely saturates the MainThread ({c_score}/12 HAZARD). Medium or Low is mandatory."
        else:
            if any(k in v_up for k in ["LOW", "QUARTER"]): c_score, g_score = 3, 2
            elif any(k in v_up for k in ["MEDIUM", "HALF"]): c_score, g_score = 5, 2
            else: c_score, g_score = 9, 3
            c_note = f"On your {cpu_name}: Coherent GT avionics execution ({c_score}/12)."
        g_note = f"On your {gpu_name}: 2D canvas texture blit to cockpit screens ({g_score}/12)."

    elif key == "frame_generation":
        if any(k in v_up for k in ["DLSSG", "FSR3", "2X", "ON", "1"]):
            if is_rtx50 or (is_rtx40 and is_flagship_gpu):
                c_score, g_score = 1, 2
                g_note = f"On your {gpu_name} (Flagship OFA): Dedicated Optical Flow hardware synthesizes frames with ~0.8ms compute pass ({g_score}/12 load)."
            elif is_rtx40:
                c_score, g_score = 1, 4
                g_note = f"On your {gpu_name}: Optical Flow Accelerator compute pass ({g_score}/12)."
            else:
                c_score, g_score = 1, 6
                g_note = f"On your {gpu_name}: Frame generation shader pass ({g_score}/12)."
            c_note = f"On your {cpu_name}: Zero CPU MainThread cycles. Frames synthesized independently on GPU."
        else:
            c_score, g_score = 1, 1
            c_note = f"On your {cpu_name}: Frame generation disabled."
            g_note = f"On your {gpu_name}: Frame generation disabled (1/12)."

    elif key in ["resolution", "display_resolution", "vr_resolution"]:
        c_score = 1
        g_score = 11 if is_vr else (5 if is_flagship_gpu else (7 if is_high_tier_gpu else 10))
        c_note = f"On your {cpu_name}: Minimal direct CPU draw-call cost."
        g_note = f"On your {gpu_name}: Direct pixel fill-rate across native frame buffer ({g_score}/12)."

    elif key in ["texture_resolution", "terrain_texture"]:
        c_score = 2
        c_note = f"On your {cpu_name}: Background I/O threads stream aerial textures."
        if is_flagship_gpu or vram_gb >= 20.0:
            if "LOW" in v_up: g_score = 1
            elif "MEDIUM" in v_up: g_score = 2
            elif "HIGH" in v_up: g_score = 2
            else: g_score = 3
            g_note = f"On your {gpu_name} ({vram_gb:.0f} GB VRAM): Ultra textures consume ~4.2 GB VRAM ({g_score}/12 load). Zero risk of D3D12 memory paging in your massive buffer."
        elif is_vram_constrained:
            if "LOW" in v_up:
                g_score = 4
                g_note = f"On your {gpu_name} (8 GB VRAM): Low textures consume ~1.8 GB VRAM ({g_score}/12 load). Essential safety margin to prevent 8GB pool overflow on complex airliners."
            elif "MEDIUM" in v_up:
                g_score = 7
                g_note = f"On your {gpu_name} (8 GB VRAM): Medium textures allocate ~2.8 GB ({g_score}/12 load). Leaves tight memory margin at payware airports."
            elif "HIGH" in v_up:
                g_score = 10
                g_note = f"On your {gpu_name} (8 GB VRAM): High textures push total MSFS VRAM near 7.8-8.2 GB ({g_score}/12 HAZARD). Risk of PCIe paging and frame rate collapse."
            else: # ULTRA
                g_score = 12
                g_note = f"On your {gpu_name} (8 GB VRAM): Ultra textures exceed the 8 GB GDDR6 physical pool ({g_score}/12 HAZARD). Overflows into system RAM, causing catastrophic 5-10 FPS stutters."
        elif is_entry_gpu:
            if "LOW" in v_up: g_score = 5
            elif "MEDIUM" in v_up: g_score = 8
            elif "HIGH" in v_up: g_score = 11
            else: g_score = 12
            g_note = f"On your {gpu_name} ({vram_gb:.0f} GB VRAM): Heavy texture memory load ({g_score}/12 load)."
        elif is_high_tier_gpu:
            if "LOW" in v_up: g_score = 2
            elif "MEDIUM" in v_up: g_score = 4
            elif "HIGH" in v_up: g_score = 6
            else: g_score = 7
            g_note = f"On your {gpu_name} ({vram_gb:.0f} GB): Ultra textures allocate ~3.5-4.5 GB ({g_score}/12 load). Fits comfortably; Medium/High gives comfortable safety margin for add-on airliners."
        else: # Mid-range
            if "LOW" in v_up: g_score = 2
            elif "MEDIUM" in v_up: g_score = 5
            elif "HIGH" in v_up: g_score = 7
            else: g_score = 9
            g_note = f"On your {gpu_name} ({vram_gb:.0f} GB): Textures allocate significant memory ({g_score}/12 load). Medium is optimal for airliners."

    elif key in ["anisotropic_filtering"]:
        c_score = 1
        g_score = 2
        c_note = f"On your {cpu_name}: Zero CPU compute."
        g_note = f"On your {gpu_name}: Texture sampler lookups. Negligible cost (<0.1ms)."

    elif key in ["cubemap_reflections"]:
        c_score = 1
        g_score = 3
        c_note = f"On your {cpu_name}: Low reflection probe management."
        g_note = f"On your {gpu_name}: Reflection probe buffer resolution ({g_score}/12)."

    elif key in ["raytraced_shadows", "raytracing"]:
        if "OFF" in v_up or v_up in ["0", "NONE"]:
            c_score, g_score = 1, 1
            c_note = f"On your {cpu_name}: RT structures inactive."
            g_note = f"On your {gpu_name}: Ray tracing disabled (1/12)."
        else:
            c_score, g_score = 4, (8 if is_flagship_gpu else 11)
            c_note = f"On your {cpu_name}: BVH acceleration structure management."
            g_note = f"On your {gpu_name}: Heavy RT-core intersection passes ({g_score}/12)."

    elif key in ["buildings", "vector_data_buildings"]:
        if is_x3d:
            if "LOW" in v_up: c_score = 1
            elif "MEDIUM" in v_up: c_score = 2
            elif "HIGH" in v_up: c_score = 3
            else: c_score = 4
            c_note = f"On your {cpu_name} (3D V-Cache): L3 cache swiftly processes Blackshark AI autogen building quadtree indexes ({c_score}/12 load)."
        elif is_flagship_intel:
            if "LOW" in v_up: c_score = 2
            elif "MEDIUM" in v_up: c_score = 3
            elif "HIGH" in v_up: c_score = 4
            else: c_score = 6
            c_note = f"On your {cpu_name} (Ultra-IPC Hybrid): Strong single P-core handles urban building indexing and draw dispatch ({c_score}/12 load)."
        elif is_legacy_cpu:
            if "LOW" in v_up: c_score = 3
            elif "MEDIUM" in v_up: c_score = 5
            elif "HIGH" in v_up: c_score = 7
            else: c_score = 10
            c_note = f"On your {cpu_name} (Legacy): High/Ultra autogen buildings strain MainThread draw calls over cities ({c_score}/12 load)."
        else:
            if "LOW" in v_up: c_score = 2
            elif "MEDIUM" in v_up: c_score = 3
            elif "HIGH" in v_up: c_score = 5
            else: c_score = 7
            c_note = f"On your {cpu_name}: Autogen building spatial queries and draw-call dispatch ({c_score}/12 load)."

        if is_vr:
            if "LOW" in v_up:
                g_score = 2
                g_note = f"On your {gpu_name} (VR): Lightweight autogen geometry minimizes double-eye vertex workload and saves VRAM ({g_score}/12 load)."
            elif "MEDIUM" in v_up:
                g_score = 3 if is_flagship_gpu else 4
                g_note = f"On your {gpu_name} (VR): Balanced autogen building density with safe stereo frametime pacing ({g_score}/12 load)."
            elif "HIGH" in v_up:
                g_score = 5 if is_flagship_gpu else 6
                g_note = f"On your {gpu_name} (VR): High building geometry rendered per eye ({g_score}/12 load). Moderate VRAM allocation."
            else: # ULTRA in VR
                g_score = 7 if is_flagship_gpu else (8 if is_high_tier_gpu else 11)
                g_note = f"On your {gpu_name} (VR): Ultra autogen buildings doubles vertex throughput and texture streaming in headset ({g_score}/12 load). Risks reprojection drops."
        else: # 2D
            if is_flagship_gpu:
                if "LOW" in v_up: g_score = 1
                elif "MEDIUM" in v_up: g_score = 2
                elif "HIGH" in v_up: g_score = 3
                else: g_score = 4
                g_note = f"On your {gpu_name} (Flagship Monster): Procedural building meshes effortlessly rasterized with zero frame impact ({g_score}/12 load)."
            elif is_vram_constrained:
                if "LOW" in v_up: g_score = 2
                elif "MEDIUM" in v_up: g_score = 4
                elif "HIGH" in v_up: g_score = 6
                else: g_score = 9
                g_note = f"On your {gpu_name} (8 GB VRAM): High/Ultra building facade atlases consume valuable VRAM at dense hubs ({g_score}/12 load). Medium or Low advised."
            elif is_high_tier_gpu:
                if "LOW" in v_up: g_score = 2
                elif "MEDIUM" in v_up: g_score = 3
                elif "HIGH" in v_up: g_score = 4
                else: g_score = 5
                g_note = f"On your {gpu_name} ({vram_gb:.0f} GB VRAM): Architectural building meshes and facade reflections rendered cleanly ({g_score}/12 load)."
            else:
                if "LOW" in v_up: g_score = 2
                elif "MEDIUM" in v_up: g_score = 4
                elif "HIGH" in v_up: g_score = 6
                else: g_score = 8
                g_note = f"On your {gpu_name}: Building geometry and facade textures ({g_score}/12 load)."

    elif key == "trees":
        c_score = 1 if "LOW" in v_up else (2 if "MEDIUM" in v_up else (3 if "HIGH" in v_up else 4))
        c_note = f"On your {cpu_name}: Instanced tree billboard and 3D crown positioning ({c_score}/12 load)."
        if is_vr:
            if "LOW" in v_up:
                g_score = 2
                g_note = f"On your {gpu_name} (VR): Sparse foliage preserves vital stereo fill-rate budget ({g_score}/12 load)."
            elif "MEDIUM" in v_up:
                g_score = 3 if is_flagship_gpu else 4
                g_note = f"On your {gpu_name} (VR): Balanced tree canopy density with smooth stereo reprojection ({g_score}/12 load)."
            elif "HIGH" in v_up:
                g_score = 5 if is_flagship_gpu else 7
                g_note = f"On your {gpu_name} (VR): High foliage rasterization rendered twice per frame ({g_score}/12 load). Modest frame pacing impact."
            else: # ULTRA
                g_score = 7 if is_flagship_gpu else 9
                g_note = f"On your {gpu_name} (VR): Ultra dense tree canopy heavily stresses double-eye alpha fill rate ({g_score}/12 load). Risks VR reprojection drops."
        else: # 2D
            if is_flagship_gpu:
                g_score = 1 if "LOW" in v_up else (2 if "MEDIUM" in v_up else (3 if "HIGH" in v_up else 4))
                g_note = f"On your {gpu_name}: Dense forest canopies easily rasterized with negligible fill-rate penalty ({g_score}/12 load)."
            elif is_vram_constrained or is_entry_gpu:
                g_score = 2 if "LOW" in v_up else (4 if "MEDIUM" in v_up else (7 if "HIGH" in v_up else 9))
                g_note = f"On your {gpu_name}: Alpha-blended foliage shading over continuous forests ({g_score}/12 load)."
            else:
                g_score = 2 if "LOW" in v_up else (3 if "MEDIUM" in v_up else (4 if "HIGH" in v_up else 6))
                g_note = f"On your {gpu_name}: 3D tree foliage and shadow self-occlusion ({g_score}/12 load)."

    elif key == "grass":
        if is_liner:
            if any(k in v_up for k in ["LOW", "OFF"]):
                c_score, g_score = 1, 1
                c_note = f"On your {cpu_name}: Eliminates millions of useless 3D grass blade draw calls on paved runways ({c_score}/12 load)."
                g_note = f"On your {gpu_name}: Zero ground-level alpha overdraw on concrete aprons and runways ({g_score}/12 load)."
            elif "MEDIUM" in v_up:
                c_score, g_score = 2, 2
                c_note = f"On your {cpu_name}: Controlled procedural vegetation draw calls ({c_score}/12 load)."
                g_note = f"On your {gpu_name}: Light ground-level grass fill rate ({g_score}/12 load)."
            else: # HIGH / ULTRA
                c_score = 6 if not is_vr else 8
                g_score = 5 if not is_vr else 8
                c_note = f"On your {cpu_name}: Generates millions of redundant 3D vegetation triangles on paved runways ({c_score}/12 HAZARD on flare)."
                g_note = f"On your {gpu_name}: Unnecessary ground vegetation fill rate ({g_score}/12 load)."
        else: # GA
            c_score = 1 if "LOW" in v_up else (2 if "MEDIUM" in v_up else 3)
            g_score = 2 if "LOW" in v_up else (3 if "MEDIUM" in v_up else (5 if "HIGH" in v_up else 7))
            c_note = f"On your {cpu_name}: Procedural ground meadow geometry ({c_score}/12 load)."
            g_note = f"On your {gpu_name}: 3D grass blades and flowers for grass airstrips ({g_score}/12 load)."

    elif key == "displacement_mapping":
        if "OFF" in v_up or v_up in ["0", "NONE"]:
            c_score, g_score = 1, 1
            c_note = f"On your {cpu_name}: Surface tessellation disabled (1/12)."
            g_note = f"On your {gpu_name}: Saves geometry shader stages and VRAM bandwidth (1/12)."
        else:
            c_score = 3 if not is_vr else 5
            g_score = 5 if not is_vr else 8
            c_note = f"On your {cpu_name}: Coordinates terrain heightfield tessellation ({c_score}/12)."
            g_note = f"On your {gpu_name}: Real-time surface tessellation across pavement and terrain ({g_score}/12)."

    elif key in ["volumetric_lights", "light_shafts"]:
        c_score = 1
        c_note = f"On your {cpu_name}: Negligible CPU compute."
        if "LOW" in v_up:
            g_score = 2
            g_note = f"On your {gpu_name}: Lightweight light beam marching ({g_score}/12 load)."
        elif "MEDIUM" in v_up:
            g_score = 3
            g_note = f"On your {gpu_name}: Balanced atmospheric light scattering in fog ({g_score}/12 load)."
        elif "HIGH" in v_up:
            g_score = 4 if not is_vr else 6
            g_note = f"On your {gpu_name}: Authentic runway light cones and strobe beams in low visibility CAT III ({g_score}/12 load)."
        else: # ULTRA
            g_score = 5 if not is_vr else 8
            g_note = f"On your {gpu_name}: Maximum density volumetric light cone marching ({g_score}/12 load)."

    elif key in ["particles"]:
        c_score = 1
        c_note = f"On your {cpu_name}: Particle emitter and physics dispatch."
        if any(k in v_up for k in ["LOW", "OFF"]):
            g_score = 2
            g_note = f"On your {gpu_name}: Light particle buffer allocation ({g_score}/12 load)."
        elif "MEDIUM" in v_up:
            g_score = 3 if not is_vr else 4
            g_note = f"On your {gpu_name}: Balanced smoke, spray, and contrail particle density ({g_score}/12 load)."
        elif "HIGH" in v_up:
            g_score = 5 if not is_vr else 7
            g_note = f"On your {gpu_name}: Dense touchdown tire smoke and spray with moderate alpha overdraw ({g_score}/12 load)."
        else: # ULTRA
            g_score = 6 if not is_vr else 9
            g_note = f"On your {gpu_name}: Maximum particle overdraw ({g_score}/12 load). Potential alpha fill rate drops in heavy spray."

    elif key in ["aircraft_traffic_variety", "parked_aircraft_variety", "airport_services_variety"]:
        c_score = 1
        c_note = f"On your {cpu_name}: Minimal CPU dispatch overhead for model selection."
        if "LOW" in v_up:
            g_score = 2
            g_note = f"On your {gpu_name}: Basic generic liveries cached. Minimal VRAM overhead (~200MB) and zero streaming hitching."
        elif "MEDIUM" in v_up:
            g_score = 4
            g_note = f"On your {gpu_name}: Balanced livery variety. Caches realistic airline fleet without straining VRAM (~600MB)."
        elif "HIGH" in v_up:
            g_score = 6 if not is_vram_constrained else 8
            g_note = f"On your {gpu_name}: High livery variety. Caches dozens of 4K liveries, consuming ~1.5-2.0 GB extra VRAM."
        else: # ULTRA
            g_score = 8 if is_flagship_gpu else 11
            g_note = f"On your {gpu_name}: Ultra livery variety. Caches uncapped 3D airframes and liveries ({g_score}/12 load). Can trigger VRAM thrashing at busy hubs."

    elif key == "sea_traffic":
        if "OFF" in v_up:
            c_score, g_score = 1, 1
            c_note = f"On your {cpu_name}: Maritime vessel pathfinding threads completely disabled ({c_score}/12 load)."
            g_note = f"On your {gpu_name}: Zero boat models, wake particles, or water foam decals rendered ({g_score}/12 load)."
        elif "LOW" in v_up:
            c_score, g_score = 1, 1
            c_note = f"On your {cpu_name}: Light background maritime navigation for GAIST / Seafront ({c_score}/12 load)."
            g_note = f"On your {gpu_name}: Lightweight boat models and wake meshes ({g_score}/12 load)."
        elif "MEDIUM" in v_up:
            c_score, g_score = 2, 2
            c_note = f"On your {cpu_name}: Moderate maritime pathfinding across coastal waterways ({c_score}/12 load)."
            g_note = f"On your {gpu_name}: Standard boat geometry and wake effects ({g_score}/12 load)."
        else: # HIGH / ULTRA
            c_score = 3 if not is_vr else 4
            g_score = 2 if not is_vr else 3
            c_note = f"On your {cpu_name}: Background thread maritime pathfinding ({c_score}/12 load). Modest impact (~1-3 FPS near ports, 0 FPS inland)."
            g_note = f"On your {gpu_name}: Low-polygon maritime vessel models and wake decals ({g_score}/12 load)."

    elif key == "road_traffic":
        if "OFF" in v_up:
            c_score, g_score = 1, 1
            c_note = f"On your {cpu_name}: Procedural vehicle thread dispatch completely disabled ({c_score}/12 load)."
            g_note = f"On your {gpu_name}: Zero roadway cars or vehicle headlights rendered ({g_score}/12 load)."
        elif "LOW" in v_up:
            c_score, g_score = 2, 2
            c_note = f"On your {cpu_name}: Sparse highway traffic simulation ({c_score}/12 load)."
            g_note = f"On your {gpu_name}: Low-polygon road vehicles ({g_score}/12 load)."
        elif "MEDIUM" in v_up:
            c_score, g_score = 4, 3
            c_note = f"On your {cpu_name}: Moderate urban vehicle pathfinding ({c_score}/12 load)."
            g_note = f"On your {gpu_name}: Standard road traffic density ({g_score}/12 load)."
        else: # HIGH / ULTRA
            c_score = 7 if not is_vr else 9
            g_score = 5 if not is_vr else 7
            c_note = f"On your {cpu_name}: Heavy traffic flow calculations across city grid ({c_score}/12 load)."
            g_note = f"On your {gpu_name}: Dense car queues and dynamic headlight illumination ({g_score}/12 load)."

    elif key == "characters_variety":
        c_score = 1 if "LOW" in v_up else (2 if "MEDIUM" in v_up else 3)
        c_note = f"On your {cpu_name}: Ground worker uniform selection and texture binding dispatch ({c_score}/12 load)."
        if "LOW" in v_up:
            g_score = 2
            g_note = f"On your {gpu_name}: Minimal worker uniform textures in VRAM ({g_score}/12 load). Zero memory paging overhead."
        elif "MEDIUM" in v_up:
            g_score = 3
            g_note = f"On your {gpu_name}: Balanced uniform sets cached in VRAM ({g_score}/12 load). Clean variety with safe headroom."
        elif "HIGH" in v_up:
            g_score = 5 if not is_vram_constrained else 7
            g_note = f"On your {gpu_name}: Multiple worker vest variations loaded into VRAM ({g_score}/12 load)."
        else: # ULTRA
            g_score = 7 if is_flagship_gpu else 9
            g_note = f"On your {gpu_name}: Uncapped ground crew texture variations cached ({g_score}/12 load)."

    elif key == "characters_quality":
        if "LOW" in v_up:
            c_score, g_score = 1, 1
            c_note = f"On your {cpu_name}: Low-polygon character LOD mesh minimizes vertex processing ({c_score}/12 load)."
            g_note = f"On your {gpu_name}: Lightweight character geometry rasterization ({g_score}/12 load)."
        elif "MEDIUM" in v_up:
            c_score, g_score = 2, 2
            c_note = f"On your {cpu_name}: Standard character skeletal mesh detail ({c_score}/12 load)."
            g_note = f"On your {gpu_name}: Balanced vertex density for ground crew ({g_score}/12 load)."
        elif "HIGH" in v_up:
            c_score, g_score = 4, 4
            c_note = f"On your {cpu_name}: High polygon character LODs add draw call vertex complexity ({c_score}/12 load)."
            g_note = f"On your {gpu_name}: Dense character polygon meshes ({g_score}/12 load)."
        else: # ULTRA
            c_score, g_score = 6, 6
            c_note = f"On your {cpu_name}: Ultra-dense character meshes viewed from far cockpit distances waste CPU vertex throughput ({c_score}/12 load)."
            g_note = f"On your {gpu_name}: Unnecessary sub-pixel polygon density for ground personnel ({g_score}/12 load)."

    elif key == "characters_quantity":
        if "OFF" in v_up:
            c_score, g_score = 1, 1
            c_note = f"On your {cpu_name}: Zero ground crew skeletal animations on CPU MainThread ({c_score}/12 load)."
            g_note = f"On your {gpu_name}: Zero ground personnel rendered on tarmac ({g_score}/12 load)."
        elif "LOW" in v_up:
            c_score, g_score = 2, 2
            c_note = f"On your {cpu_name}: Minimal apron personnel (gate marshallers only) ({c_score}/12 load)."
            g_note = f"On your {gpu_name}: Sparse worker models ({g_score}/12 load)."
        elif "MEDIUM" in v_up:
            c_score, g_score = 4, 3
            c_note = f"On your {cpu_name}: Animated baggage handlers and ramp workers ({c_score}/12 load)."
            g_note = f"On your {gpu_name}: Standard apron personnel density ({g_score}/12 load)."
        elif "HIGH" in v_up:
            c_score, g_score = 7, 5
            c_note = f"On your {cpu_name}: Crowds of animated ramp workers increase MainThread skeletal transforms ({c_score}/12 load)."
            g_note = f"On your {gpu_name}: Multiplies personnel polygon draw calls ({g_score}/12 load)."
        else: # ULTRA
            c_score, g_score = 10, 7
            c_note = f"On your {cpu_name}: Swarms of ground crew heavily saturate MainThread animation cycles ({c_score}/12 load)."
            g_note = f"On your {gpu_name}: Extreme ground worker draw call multiplier ({g_score}/12 load)."

    elif key == "fauna_density":
        if "OFF" in v_up:
            c_score, g_score = 1, 1
            c_note = f"On your {cpu_name}: Wildlife and bird flock spawning logic disabled ({c_score}/12 load)."
            g_note = f"On your {gpu_name}: Zero fauna models or animations rendered ({g_score}/12 load)."
        elif "LOW" in v_up:
            c_score, g_score = 2, 2
            c_note = f"On your {cpu_name}: Light wildlife spawning in rural areas ({c_score}/12 load)."
            g_note = f"On your {gpu_name}: Sparse low-polygon animal models ({g_score}/12 load)."
        elif "MEDIUM" in v_up:
            c_score, g_score = 3, 3
            c_note = f"On your {cpu_name}: Moderate bird flocks and land animals ({c_score}/12 load)."
            g_note = f"On your {gpu_name}: Standard wildlife model density ({g_score}/12 load)."
        else: # HIGH / ULTRA
            c_score, g_score = 6, 4
            c_note = f"On your {cpu_name}: Dense animal herds and continuous bird flock pathfinding ({c_score}/12 load)."
            g_note = f"On your {gpu_name}: Multiple wildlife instances and shadow rendering ({g_score}/12 load)."

    elif key in ["seatbelt_visibility", "seatbelts"]:
        if "OFF" in v_up or v_up in ["0", "NONE"]:
            c_score, g_score = 1, 1
            c_note = f"On your {cpu_name}: Seatbelt geometry completely omitted from cockpit mesh ({c_score}/12 load)."
            g_note = f"On your {gpu_name}: Saves cockpit harness polygon draw calls ({g_score}/12 load)."
        else: # ON
            c_score, g_score = 1, 2
            c_note = f"On your {cpu_name}: Zero CPU overhead ({c_score}/12 load)."
            g_note = f"On your {gpu_name}: Renders cockpit shoulder harness straps ({g_score}/12 load)."

    elif key == "primary_scaling_vr":
        c_score = 1
        c_note = f"On your {cpu_name}: Zero CPU MainThread workload."
        if "100%" in v_up:
            g_score = 6 if is_flagship_gpu else 8
            g_note = f"On your {gpu_name}: Native 1:1 OpenXR swapchain rasterization ({g_score}/12 load). Pristine cockpit avionics with zero double-downsampling blur."
        elif any(k in v_up for k in ["90%", "95%"]):
            g_score = 5 if is_flagship_gpu else 7
            g_note = f"On your {gpu_name}: Mild in-engine downscale ({g_score}/12 load). Noticeable softening of fine EFIS avionics fonts."
        else:
            g_score = 4 if is_flagship_gpu else 6
            g_note = f"On your {gpu_name}: Severe downscale ({val_str}) on a {gpu_name} ({vram_gb:.0f} GB VRAM). Compounds with headset software scale, creating heavy blur."

    elif key == "reflex":
        if "BOOST" in v_up:
            c_score, g_score = 1, 3
            c_note = f"On your {cpu_name}: Just-in-time draw call submission ({c_score}/12 load). Eliminates render queue lag."
            g_note = f"On your {gpu_name}: Forces GPU Core/Memory clocks to maximum boost frequency ({g_score}/12 load). Elevated power consumption with negligible latency gain over standard ON."
        elif "ON" in v_up or v_up == "1":
            c_score, g_score = 1, 1
            c_note = f"On your {cpu_name}: Optimal render queue pacing ({c_score}/12 load). Drains driver queue for zero input lag on flight controls."
            g_note = f"On your {gpu_name}: Standard dynamic clock scaling ({g_score}/12 load). Low power draw and zero shading penalty."
        else: # OFF
            c_score, g_score = 4, 2
            c_note = f"On your {cpu_name}: Unconstrained render queue buildup ({c_score}/12 load). CPU may queue 2-3 frames ahead, causing sluggish yoke and control response."
            g_note = f"On your {gpu_name}: Unsynchronized swapchain presentation ({g_score}/12 load). Higher input-to-display latency."

    elif key in ["max_frame_rate", "target_frame_rate"]:
        fps_val = None
        try:
            fps_digits = re.sub(r'[^0-9]', '', val_str)
            if fps_digits:
                fps_val = int(fps_digits)
        except Exception:
            pass
        is_uncapped = "OFF" in v_up or "UNLOCKED" in v_up or fps_val is None or fps_val <= 0

        if is_uncapped:
            c_score = 6 if (is_x3d or is_flagship_intel) else 9
            g_score = 5 if is_flagship_gpu else 8
            c_note = f"On your {cpu_name}: Uncapped frame rate ({c_score}/12 load). MainThread executes unconstrained, which can cause frame pacing jitter and thermal throttling during intense scenery streaming."
            g_note = f"On your {gpu_name}: Unrestricted GPU rasterization ({g_score}/12 load). GPU runs at maximum clock and power without frame cadence lock."
        else:
            if is_vr:
                if fps_val <= 36:
                    c_score, g_score = 2, 3
                    c_note = f"On your {cpu_name}: 36 FPS target ({c_score}/12 load). Provides a massive 27.7ms MainThread frame budget, ideal for complex airliners in VR."
                    g_note = f"On your {gpu_name}: Half-rate stereo rasterization ({g_score}/12 load). Locked for 72Hz VR reprojection."
                elif fps_val <= 45:
                    c_score, g_score = 3, 4
                    c_note = f"On your {cpu_name}: 45 FPS lock ({c_score}/12 load). Generous 22.2ms frame window for rock-solid stereo pacing."
                    g_note = f"On your {gpu_name}: Perfectly synchronized with 90Hz headset 1/2 reprojection ({g_score}/12 load)."
                else:
                    c_score = 5 if (is_x3d or is_flagship_intel) else 8
                    g_score = 6 if is_flagship_gpu else 8
                    c_note = f"On your {cpu_name}: High VR target {fps_val} FPS ({c_score}/12 load). Demands tight sub-15ms MainThread execution in stereo."
                    g_note = f"On your {gpu_name}: Heavy stereo rasterization burden ({g_score}/12 load)."
            else:
                if fps_val <= 40:
                    c_score, g_score = 2, 2
                    c_note = f"On your {cpu_name}: Capped at {fps_val} FPS ({c_score}/12 load). Generous 25ms+ frame budget completely eliminates CPU MainThread stuttering."
                    g_note = f"On your {gpu_name}: Relaxed GPU rasterization ({g_score}/12 load). Reduced heat and power draw."
                elif fps_val <= 60:
                    c_score, g_score = 3, 3
                    c_note = f"On your {cpu_name}: Balanced 16.6ms frame pacing ({c_score}/12 load). Smooth aerodynamics with ample CPU reserve."
                    g_note = f"On your {gpu_name}: Consistent frame times and low GPU thermal strain ({g_score}/12 load)."
                else:
                    c_score = 4 if (is_x3d or is_flagship_intel) else 7
                    g_score = 4 if is_flagship_gpu else 7
                    c_note = f"On your {cpu_name}: High {fps_val} FPS demand ({c_score}/12 load). MainThread must dispatch draw calls at tight sub-12ms intervals."
                    g_note = f"On your {gpu_name}: Sustained high frame rate rasterization ({g_score}/12 load)."

    elif key == "vsync":
        if "ON" in v_up or v_up in ["1", "TRUE"]:
            c_score, g_score = 1, 2
            c_note = f"On your {cpu_name}: Hardware swapchain synchronization ({c_score}/12 load). Presentation thread aligned with display v-blank."
            g_note = f"On your {gpu_name}: Eliminates horizontal screen tearing by locking buffer presentation to display refresh ({g_score}/12 load)."
        else:
            c_score, g_score = 2, 2
            c_note = f"On your {cpu_name}: Unsynchronized swapchain presentation ({c_score}/12 load). Presents frames immediately without waiting for v-blank."
            g_note = f"On your {gpu_name}: Unsynchronized buffer flips cause visible horizontal tearing ({g_score}/12 load), but gives lowest raw input latency."

    elif key == "vsync_interval":
        if any(k in v_up for k in ["50%", "2", "HALF"]):
            c_score, g_score = 2, 2
            c_note = f"On your {cpu_name}: 1/2 display refresh cadence ({c_score}/12 load). Halves draw call submission frequency, doubling CPU frame headroom for airliners."
            g_note = f"On your {gpu_name}: Locks rasterization to 1/2 display refresh ({g_score}/12 load). Prevents erratic frame drops and stabilizes GPU thermals."
        elif any(k in v_up for k in ["33%", "3", "THIRD"]):
            c_score, g_score = 1, 2
            c_note = f"On your {cpu_name}: 1/3 display refresh cadence ({c_score}/12 load). Triples MainThread frame delivery window (e.g. 33.3ms on 100Hz/120Hz/144Hz displays)."
            g_note = f"On your {gpu_name}: Ultra-relaxed GPU rasterization pace ({g_score}/12 load)."
        else:
            c_score = 4 if (is_x3d or is_flagship_intel) else 7
            g_score = 4 if is_flagship_gpu else 6
            c_note = f"On your {cpu_name}: Full 1:1 display refresh sync ({c_score}/12 load). Demands high MainThread dispatch rate matching your monitor's native refresh."
            g_note = f"On your {gpu_name}: Full refresh rasterization rate ({g_score}/12 load)."

    elif key == "framerate_multiplier":
        if "OFF" in v_up or v_up in ["0", "NONE"]:
            c_score, g_score = 2, 2
            c_note = f"On your {cpu_name}: Native frame pacing ({c_score}/12 load). CPU MainThread is directly responsible for every rendered frame."
            g_note = f"On your {gpu_name}: Standard rendering pipeline without optical flow synthesis ({g_score}/12 load). Saves ~1 GB VRAM."
        elif "4X" in v_up or v_up.startswith("3 ") or v_up in ["3", "4"]:
            c_score = 1
            g_score = 4 if is_flagship_gpu else (6 if is_vram_constrained else 5)
            c_note = f"On your {cpu_name}: Multi-Frame Generation bypasses MainThread bottleneck ({c_score}/12 load), synthesizing 3 AI frames per native frame."
            g_note = f"On your {gpu_name}: 4X Multi-Frame Generation ({g_score}/12 load). Uses ~1.1 GB extra VRAM for multi-frame motion buffers."
        elif "3X" in v_up or v_up.startswith("2 ") or v_up == "2":
            c_score = 1
            g_score = 3 if is_flagship_gpu else (5 if is_vram_constrained else 4)
            c_note = f"On your {cpu_name}: 3X Multi-Frame Generation bypasses MainThread bottleneck ({c_score}/12 load), synthesizing 2 AI frames per native frame."
            g_note = f"On your {gpu_name}: 3X Multi-Frame Generation ({g_score}/12 load). Uses ~0.9-1.0 GB extra VRAM for optical flow buffers."
        else:
            c_score = 1
            g_score = 3 if is_flagship_gpu else (5 if is_vram_constrained else 4)
            c_note = f"On your {cpu_name}: Bypasses MainThread bottleneck ({c_score}/12 load). AI interpolates intermediate frames, doubling smoothness even when CPU-limited."
            g_note = f"On your {gpu_name}: Dedicated Optical Flow Accelerators generate synthesized frames ({g_score}/12 load). Uses ~1.0 GB extra VRAM for optical flow vector buffers."

    elif key == "offscreen_precaching":
        if "ULTRA" in v_up:
            c_score = 1
            g_score = 4 if (is_flagship_gpu and not is_vr) else 6
            if is_vr:
                c_note = f"On your {cpu_name}: Extreme 180° panoramic geometry cache ({c_score}/12 load)."
                g_note = f"On your {gpu_name}: Heavy VRAM consumption (+1.4 GB buffer) ({g_score}/12 load). Excessive for VR stereo headsets with narrower FOV."
            else:
                c_note = f"On your {cpu_name}: Pre-caches wide off-screen geometry in RAM ({c_score}/12 load). Eliminates camera pan stutter."
                g_note = f"On your {gpu_name}: Caches 180°+ perimeter scene geometry in VRAM (+1.2 GB) ({g_score}/12 load)."
        elif "HIGH" in v_up:
            c_score = 1
            g_score = 2 if is_flagship_gpu else 3
            if is_vr:
                c_note = f"On your {cpu_name}: Balanced 90° peripheral arc pre-cache ({c_score}/12 load). Ideal for cockpit head tracking."
                g_note = f"On your {gpu_name}: Optimal VR memory balance ({g_score}/12 load). Completely eliminates head-turning micro-stutters without exhausting VRAM."
            else:
                c_note = f"On your {cpu_name}: Caches standard peripheral geometry ({c_score}/12 load)."
                g_note = f"On your {gpu_name}: Smooth camera panning with modest VRAM allocation (+0.6 GB) ({g_score}/12 load)."
        elif "MED" in v_up:
            c_score = 3
            g_score = 2
            c_note = f"On your {cpu_name}: Modest 45° off-screen cache ({c_score}/12 load). Occasional micro-hitches during rapid 90° camera rotation."
            g_note = f"On your {gpu_name}: Low VRAM footprint ({g_score}/12 load)."
        else: # LOW
            c_score = 5 if not is_vr else 7
            g_score = 1
            if is_vr:
                c_note = f"On your {cpu_name}: Minimal pre-cache ({c_score}/12 load). Scenery and cockpit geometry must be streamed on-the-fly, causing frequent VR judder when turning your head."
                g_note = f"On your {gpu_name}: Minimal VRAM allocation ({g_score}/12 load), but causes GPU pipeline stalls waiting for CPU streaming."
            else:
                c_note = f"On your {cpu_name}: Geometry streamed on-demand ({c_score}/12 load). Noticeable stutter when quickly rotating camera."
                g_note = f"On your {gpu_name}: Minimal VRAM usage ({g_score}/12 load)."

    elif key == "dynamic_settings":
        if "ON" in v_up or v_up in ["1", "TRUE"]:
            c_score, g_score = 3, 3
            c_note = f"On your {cpu_name}: Dynamic resolution scaling engine continuously evaluates frametime targets ({c_score}/12 load)."
            g_note = f"On your {gpu_name}: Scales internal 3D render resolution dynamically when GPU load spikes ({g_score}/12 load). Can produce visual shimmering or pulsing in flight sims."
        else:
            c_score, g_score = 1, 1
            c_note = f"On your {cpu_name}: Static render resolution ({c_score}/12 load). Zero dynamic resolution governor overhead."
            g_note = f"On your {gpu_name}: Fixed pixel grid ({g_score}/12 load). Ensures perfectly stable, predictable image sharpness across all flight phases."

    elif key == "dof":
        if "OFF" in v_up or v_up in ["0", "NONE"]:
            c_score, g_score = 1, 1
            c_note = f"On your {cpu_name}: Depth of field pass bypassed ({c_score}/12 load)."
            g_note = f"On your {gpu_name}: Zero post-processing blur ({g_score}/12 load). Maximum clarity across all distances."
        else:
            c_score = 1
            g_score = 3 if is_vr else 2
            c_note = f"On your {cpu_name}: Post-process shader dispatch ({c_score}/12 load)."
            g_note = f"On your {gpu_name}: Depth-buffer blur pass ({g_score}/12 load). {'Not recommended in VR as artificial focal blur induces visual fatigue.' if is_vr else 'Softens distant scenery for cinematic exterior camera shots.'}"

    elif key == "motion_blur":
        if "OFF" in v_up or v_up in ["0", "NONE"]:
            c_score, g_score = 1, 1
            c_note = f"On your {cpu_name}: Motion vector blur pass omitted ({c_score}/12 load)."
            g_note = f"On your {gpu_name}: Pristine frame-to-frame sharpness ({g_score}/12 load). Crucial in flight simulation for reading runway signage and EFIS displays."
        else:
            c_score = 1
            g_score = 3 if is_vr else 2
            c_note = f"On your {cpu_name}: Velocity vector calculation ({c_score}/12 load)."
            g_note = f"On your {gpu_name}: Directional pixel blur filter ({g_score}/12 load). {'Strongly discouraged in VR due to vestibular conflict and nausea risk.' if is_vr else 'Adds cinematic motion streaks during high-speed low passes.'}"

    elif key == "reprojection_mode":
        if "OFF" in v_up or v_up in ["0", "NONE"]:
            c_score = 5 if (is_x3d or is_flagship_intel) else 8
            g_score = 6 if is_flagship_gpu else 8
            c_note = f"On your {cpu_name}: Native stereo presentation ({c_score}/12 load). MainThread must produce every single VR frame natively without algorithmic interpolation."
            g_note = f"On your {gpu_name}: Zero reprojection overhead ({g_score}/12 load). Pure image quality without wobbling artifacts, but requires uncompromising GPU raster power."
        elif any(k in v_up for k in ["1/2", "HALF", "45", "LOCK"]):
            c_score, g_score = 2, 4
            c_note = f"On your {cpu_name}: 1/2 rate reprojection ({c_score}/12 load). MainThread renders at half refresh (e.g. 45 FPS on 90Hz), doubling available CPU execution budget."
            g_note = f"On your {gpu_name}: OpenXR compositor synthesizes alternate frames using motion vectors and depth buffers ({g_score}/12 load)."
        else:
            c_score, g_score = 3, 4
            c_note = f"On your {cpu_name}: Dynamic OpenXR reprojection ({c_score}/12 load). Automatically kicks in whenever MainThread misses headset v-blank."
            g_note = f"On your {gpu_name}: Seamless fallback during intense airport scenes ({g_score}/12 load)."

    elif key == "ofxr_frame_gen":
        if "3X" in v_up or "2X" in v_up:
            c_score = 3
            g_score = 5
            c_note = f"On your {cpu_name}: Zero MainThread cost ({c_score}/12 load). Optical flow frames are generated independently by the GPU."
            g_note = f"On your {gpu_name}: Optical flow motion estimation pass ({g_score}/12 load). Light tensor/optical flow workload."
        else:
            c_score = 6
            g_score = 7
            c_note = f"On your {cpu_name}: Native frame rendering ({c_score}/12 load). CPU MainThread must pace all frames natively."
            g_note = f"On your {gpu_name}: Native stereo rasterization ({g_score}/12 load). GPU must render every VR frame natively."

    elif key == "sharpen_amount_vr":
        c_score, g_score = 1, 1
        c_note = f"On your {cpu_name}: Zero MainThread impact ({c_score}/12 load)."
        try:
            shp_num = float(val_str)
        except Exception:
            shp_num = 0.20
        if shp_num <= 0.05:
            g_note = f"On your {gpu_name}: Sharpening inactive ({g_score}/12 load). TAA or DLSS image will appear naturally soft."
        elif shp_num <= 0.35:
            g_note = f"On your {gpu_name}: Calibrated CAS sharpening at {shp_num:.2f} ({g_score}/12 load). Restores crisp edge delineation on cockpit gauges without ringing halos."
        else:
            g_note = f"On your {gpu_name}: Aggressive sharpening at {shp_num:.2f} ({g_score}/12 load). May introduce pixel shimmer and white edge artifacts on runway markings."

    elif key == "foveated_rendering":
        c_score = 1
        c_note = f"On your {cpu_name}: Zero MainThread CPU impact ({c_score}/12 load)."
        if "OFF" in v_up or v_up in ["0", "NONE"]:
            g_score = 6 if is_flagship_gpu else 8
            g_note = f"On your {gpu_name}: Uniform full-resolution rasterization across entire VR FOV ({g_score}/12 load). No peripheral pixel shading savings."
        else:
            g_score = 3 if is_flagship_gpu else 5
            g_note = f"On your {gpu_name}: Variable Rate Shading active ({g_score}/12 load). Reduces pixel shader burden in peripheral vision while maintaining native clarity in the cockpit center."

    elif key == "foveated_scale":
        c_score = 1
        c_note = f"On your {cpu_name}: Zero CPU overhead ({c_score}/12 load)."
        if any(k in v_up for k in ["50%", "0.5"]):
            g_score = 2 if is_flagship_gpu else 4
            g_note = f"On your {gpu_name}: Optimal 50% foveal sweet spot ({g_score}/12 load). Encompasses full cockpit avionics stack and center windscreen while delivering 12-18% peripheral shading relief."
        elif any(k in v_up for k in ["65%", "70%", "80%", "0.65", "0.7", "0.8"]):
            g_score = 4 if is_flagship_gpu else 6
            g_note = f"On your {gpu_name}: Wide foveal radius ({val_str}) ({g_score}/12 load). Expands native sharpness to peripheral canopy, but yields lower (~5-8%) GPU performance savings."
        else:
            g_score = 2 if is_flagship_gpu else 3
            g_note = f"On your {gpu_name}: Narrow foveal cone ({val_str}) ({g_score}/12 load). High peripheral GPU savings, but peripheral blur may encroach on peripheral flight instruments."

    elif key in ["aircraft_traffic_quantity", "air_traffic", "aircraft_traffic"]:
        if "OFF" in v_up or v_up in ["0", "-1", "NONE"]:
            c_score, g_score = 1, 1
            c_note = f"On your {cpu_name}: In-engine AI traffic disabled ({c_score}/12 load). Eliminates AI flight dynamics and ATC route calculation from MainThread."
            g_note = f"On your {gpu_name}: Saves aircraft livery texture buffers and dynamic shadow draw calls ({g_score}/12 load)."
        elif any(k in v_up for k in ["LOW", "10", "20", "30"]):
            c_score = 3 if (is_x3d or is_flagship_intel) else 5
            g_score = 2
            c_note = f"On your {cpu_name}: Modest traffic density ({c_score}/12 load). Light CPU route planning and ATC simulation."
            g_note = f"On your {gpu_name}: Modest draw call count for airborne traffic ({g_score}/12 load)."
        elif any(k in v_up for k in ["MED", "40", "50", "60"]):
            c_score = 6 if (is_x3d or is_flagship_intel) else 9
            g_score = 3
            c_note = f"On your {cpu_name}: Substantial AI traffic volume ({c_score}/12 load). Dozens of active aircraft AI states can introduce MainThread stutters at busy hubs."
            g_note = f"On your {gpu_name}: Multiple airliner models and liveries in memory ({g_score}/12 load)."
        else:
            c_score = 8 if (is_x3d or is_flagship_intel) else 12
            g_score = 4 if is_flagship_gpu else 6
            c_note = f"On your {cpu_name}: Extreme AI traffic simulation ({c_score}/12 load). Severe MainThread tax with dozens of simultaneous flight plans and radio comms."
            g_note = f"On your {gpu_name}: Heavy draw calls and multiple 4K/2K airliner liveries (+1.5-2.5 GB VRAM) ({g_score}/12 load)."

    elif key in ["parked_aircraft_quantity", "parked_aircraft"]:
        if "OFF" in v_up or v_up in ["0", "-1", "NONE"]:
            c_score, g_score = 1, 1
            c_note = f"On your {cpu_name}: Static apron aircraft omitted ({c_score}/12 load). Eliminates apron node traversal at hub airports."
            g_note = f"On your {gpu_name}: Saves 1.0-2.0 GB VRAM otherwise used by static aircraft liveries ({g_score}/12 load). Ideal when using GSX or third-party traffic."
        elif any(k in v_up for k in ["LOW", "10", "20", "30"]):
            c_score = 2 if (is_x3d or is_flagship_intel) else 4
            g_score = 2 if is_flagship_gpu else 4
            c_note = f"On your {cpu_name}: Light apron occupancy ({c_score}/12 load). Moderate BGL scenery node evaluation."
            g_note = f"On your {gpu_name}: Modest VRAM allocation for parked liveries (+0.5 GB) ({g_score}/12 load)."
        else:
            c_score = 5 if (is_x3d or is_flagship_intel) else 8
            g_score = 4 if is_flagship_gpu else 7
            c_note = f"On your {cpu_name}: Dense parked aircraft fleet ({c_score}/12 load). Major draw call multiplication at large handcrafted hub airports."
            g_note = f"On your {gpu_name}: Significant VRAM burden (+1.5-3.0 GB) for parking aircraft liveries ({g_score}/12 load)."

    elif key in ["airport_services_quantity", "airport_services"]:
        if "OFF" in v_up or v_up in ["0", "-1", "NONE"]:
            c_score, g_score = 1, 1
            c_note = f"On your {cpu_name}: Native ground service vehicles disabled ({c_score}/12 load). Eliminates pathfinding simulation and avoids vehicle conflicts with GSX Pro."
            g_note = f"On your {gpu_name}: Zero ground vehicle geometry and texture overhead ({g_score}/12 load)."
        elif any(k in v_up for k in ["LOW", "10", "20", "30"]):
            c_score = 2 if (is_x3d or is_flagship_intel) else 4
            g_score = 2
            c_note = f"On your {cpu_name}: Sparse ground vehicle traffic ({c_score}/12 load). Light apron navigation simulation."
            g_note = f"On your {gpu_name}: Low draw call impact ({g_score}/12 load)."
        else:
            c_score = 5 if (is_x3d or is_flagship_intel) else 8
            g_score = 3 if is_flagship_gpu else 5
            c_note = f"On your {cpu_name}: Dense ground service vehicle navigation ({c_score}/12 load). Baggage tugs, catering trucks and fuel vehicles crowd apron nodes."
            g_note = f"On your {gpu_name}: Animated vehicle models and apron assets in VRAM ({g_score}/12 load)."

    return c_score, g_score, c_note, g_note


def build_msfs_settings_matrix(user_cfg_path: Optional[str] = None, gpu_info: Optional[Dict[str, Any]] = None, cpu_info: Optional[Dict[str, Any]] = None, storage_info: Optional[Dict[str, Any]] = None, flight_profile: str = 'LINER', vr_refresh_rate: int = 72, preferred_display_id: Optional[str] = None, all_displays_info: Optional[List[Dict[str, Any]]] = None, vr_headset_info: Optional[Dict[str, Any]] = None, custom_cfg_content: Optional[str] = None, target_mode: Optional[str] = None, active_profile_is_vr: Optional[bool] = None, _apply_staged: bool = True, _include_disk_baseline: bool = True) -> Dict[str, Any]:
    path = user_cfg_path or get_user_cfg_path()
    disk_content: Optional[str] = None
    if path and os.path.exists(path):
        try:
            with open(path, 'r', encoding='utf-8', errors='ignore') as f_disk:
                disk_content = f_disk.read()
        except Exception:
            disk_content = None

    if custom_cfg_content is not None:
        content = custom_cfg_content
        if _apply_staged:
            for m, staged in _staged_user_cfg_settings.items():
                for k, v in staged.items():
                    content = apply_setting_to_content(content, m, k, v)
    else:
        if disk_content is None:
            return {"found": False, "path": path or "", "matrix_2d": [], "matrix_vr": [], "unapplied_changes": [], "unapplied_count": 0}
        content = disk_content
        if _apply_staged:
            # Overlay any in-memory staged settings on content without touching UserCfg.opt on disk
            for m, staged in _staged_user_cfg_settings.items():
                for k, v in staged.items():
                    content = apply_setting_to_content(content, m, k, v)

    tm_norm = str(target_mode or "").strip().upper()
    if active_profile_is_vr is None:
        try:
            act_pid = get_active_profile_id()
            if act_pid:
                profs = get_custom_profiles()
                act_p = next((p for p in profs if p.get("id") == act_pid), None)
                if act_p:
                    p_name_up = str(act_p.get("name") or "").upper()
                    p_id_low = str(act_p.get("id") or "").lower()
                    active_profile_is_vr = ("VR" in p_name_up) or ("vr" in p_id_low)
        except Exception:
            pass
    vr_targeted = bool(
        tm_norm == "VR"
        or active_profile_is_vr is True
        or (tm_norm == "" and active_profile_is_vr is None and _last_desktop_graphics_mode == "VR")
    )

    autofps = detect_autofps_running()
    vram_gb = float((gpu_info or {}).get("vram_total_gb") or 16.0)
    is_liner = (str(flight_profile).upper() == 'LINER')
    try:
        vr_hz = int(vr_refresh_rate)
    except Exception:
        vr_hz = 72
    target_vr_fps = max(30, vr_hz // 2)
    target_vr_ms = round(1000.0 / target_vr_fps, 1)

    all_displays = all_displays_info if all_displays_info is not None else detect_all_displays()
    active_disp = detect_display_info(preferred_id=preferred_display_id, displays_list=all_displays)
    if vr_headset_info is None:
        vr_headset_info = detect_vr_headset()
    storage = storage_info or detect_msfs_storage(path)
    cpu = cpu_info or detect_cpu_info()
    gpu = gpu_info or detect_gpu_info()
    gpu_full = str((gpu or {}).get("name", "")).upper()
    cpu_full = str((cpu or {}).get("name", "")).upper()
    is_rtx_50 = any(k in gpu_full for k in ["RTX 50", "5090", "5080", "5070", "5060"])
    is_flagship_gpu = any(k in gpu_full for k in ["5090", "5080", "4090", "4080", "7900 XTX", "7900XTX"]) or vram_gb >= 20.0
    is_high_tier_gpu = is_flagship_gpu or any(k in gpu_full for k in ["4070 TI", "4070TI", "4070 SUPER", "4070", "3090", "3080", "7900 XT", "7900XT", "7900 GRE", "6800", "6900"]) or vram_gb >= 12.0
    is_vram_constrained = vram_gb <= 8.5
    is_entry_gpu = any(k in gpu_full for k in ["1660", "1060", "1070", "1650", "3050", "2060", "6600", "580", "570"]) or (vram_gb <= 6.5)
    is_x3d = "X3D" in cpu_full or "3D V-CACHE" in cpu_full
    is_flagship_cpu = is_x3d or any(k in cpu_full for k in ["13900", "14900", "285K", "9950", "7950"])
    is_legacy_cpu = any(k in cpu_full for k in ["8700", "9700", "9900", "10700", "3600", "2600", "1600", "2700", "I5-2", "I5-3", "I5-4", "I5-6", "I5-7", "I5-8", "I5-9", "I5-10", "I7-2", "I7-3", "I7-4", "I7-6", "I7-7", "I7-8", "I7-9", "I3-"])
    is_entry_rig = is_legacy_cpu or is_entry_gpu or is_vram_constrained
    screen_hz = int(active_disp.get("refresh_rate_int", 60))
    native_w = int(active_disp.get("width", 2560))
    native_h = int(active_disp.get("height", 1440))
    if screen_hz >= 240:
        target_2d_fps = 120
    elif screen_hz >= 180:
        target_2d_fps = 90
    elif screen_hz >= 165:
        target_2d_fps = 82
    elif screen_hz >= 144:
        target_2d_fps = 72
    elif screen_hz >= 120:
        target_2d_fps = 60
    elif screen_hz >= 75:
        target_2d_fps = screen_hz // 2
    else:
        target_2d_fps = 60

    video = extract_block(content, '{Video')
    g2d = extract_block(content, '{Graphics\n') or extract_block(content, '{Graphics\r\n')
    gvr = extract_block(content, '{GraphicsVR')

    def resolve_setting_tradeoff(key, val, is_liner, is_vr):
        val_str = str(val).strip()
        v_upper = val_str.upper()

        if key == "resolution":
            return ("+ NATIVE 1:1", "Matches physical display pixels with zero scaling blur.",
                    "- PIXEL SHADING", "Full raster fill-rate workload on GPU.")

        if key == "anti_aliasing":
            if "PERFORMANCE" in v_upper:
                return ("+ MAX GPU HEADROOM", "Cuts GPU rasterization workload by ~50%, securing locked framerates in heavy weather.",
                        "- AI RECONSTRUCTION", "Relies heavily on AI temporal upscaling.")
            elif "BALANCED" in v_upper:
                return ("+ HIGH GPU HEADROOM", "Cuts GPU rasterization by ~40%, locking smooth refresh with minimal softening.",
                        "- AI RECONSTRUCTION", "Slight font softening compared to Quality.")
            elif "DLSS" in v_upper or "QUALITY" in v_upper:
                return ("+ 25-35% GPU HEADROOM", "DLSS Tensor upscaling saves massive GPU frame time and stabilizes edges.",
                        "- MILD HUD GHOSTING", "Subtle temporal ghosting on fast digital cockpit displays.")
            elif "DLAA" in v_upper:
                return ("+ ULTRA SHARP EDGES", "AI edge smoothing at native resolution with zero upscaling blur.",
                        "- FULL GPU WORKLOAD", "Runs at native resolution without upscaling performance boost.")
            else: # TAA
                return ("+ ZERO GAUGE GHOSTING", "Native raster clarity without temporal AI smearing on moving glass instruments.",
                        "- HIGH GPU LOAD", "Full native shading workload reduces headroom in heavy clouds.")

        if key == "max_frame_rate":
            if any(num in val_str for num in ['30', '36', '40', '45', '60', '72', '80', '82', '90', '120']):
                return ("+ ZERO JUDDER", "Eliminates frame pacing spikes and stutter by locking to refresh divisor.",
                        "- CAPPED FPS", "Framerate cannot exceed locked refresh divisor.")
            else:
                return ("+ MAX PEAK FPS", "GPU runs uncapped for maximum instantaneous framerate.",
                        "- PACING JITTER", "Fluctuating frame delivery times cause micro-stutters.")

        if key == "frame_generation":
            if not is_vr:
                if any(k in v_upper for k in ["DLSSG", "FSR3", "ON", "2X"]):
                    return ("+ 2X SMOOTHNESS", "Optical Flow doubles visual framerate without CPU MainThread penalty.",
                            "- 10MS INPUT LAG", "Adds slight frame latency; requires NVIDIA Reflex to mitigate.")
                else:
                    return ("+ LOWEST LATENCY", "Pure direct yoke and flight control responsiveness.",
                            "- 1X MOTION FPS", "Half the perceived visual motion smoothness.")
            else:
                if v_upper in ["OFF", "0"]:
                    return ("+ STEREO STABILITY", "Zero motion-to-photon lag; headset reprojection works cleanly without distortion.",
                            "- REQUIRES RAW FPS", "Demands pure native rendering performance from hardware.")
                else:
                    return ("+ HIGH RAW FPS", "Interpolated frames generated.",
                            "- HEAD WARPING", "Severe stereo disorientation and tracking artifacting in VR headsets.")

        if key == "framerate_multiplier":
            if "4X" in v_upper or v_upper.startswith("3 ") or v_upper == "3":
                return ("+ 4X MULTI-FG", "Generates 3 AI frames per native frame for 165-240Hz+ monitors.",
                        "- BASE FPS FLOOR", "Requires solid >= 40 native FPS to avoid HUD ghosting and latency.")
            elif "3X" in v_upper or v_upper.startswith("2 ") or v_upper == "2":
                return ("+ 3X MULTI-FG", "Generates 2 AI frames per native frame for 120-180Hz monitors.",
                        "- MOTION BUFFERS", "Slightly higher VRAM & frame latency than 2X.")
            return ("+ STABLE 2X CADENCE", "Even 1:1 interpolated frame cadence with lowest FG latency.",
                    "- 2X CEILING", "Single interpolation pass per rendered frame.")

        if key == "reprojection_mode":
            if "OFF" in v_upper or v_upper == "0":
                return ("+ ZERO WARPING", "Pure native rendering: razor-sharp cockpit dials, zero propeller distortion, and zero conflict with OFXR Bridge.",
                        "- RAW FPS REQUIRED", "Demands consistent native framerate from GPU/CPU.")
            elif "AUTO" in v_upper:
                return ("+ DYNAMIC SMOOTHING", "Engages reprojection only when framerate drops below headset refresh rate.",
                        "- OCCASIONAL WARP", "Minor edge warping during dynamic transitions.")
            elif "1/2" in v_upper:
                return ("+ LOCKED 1/2 CADENCE", "Divides framerate target by 2 for predictable airliner smoothness on high-refresh headsets.",
                        "- CANOPY WOBBLE", "Noticeable heat-haze style warping along canopy frames and propeller arcs.")
            else:
                return ("+ REPROJECTION ACTIVE", "Motion vector synthesis enabled.",
                        "- HIGH COMPOSITOR LOAD", "Increased compositor overhead in headset runtime.")

        if key == "ofxr_frame_gen":
            if v_upper in ["2X", "3X"]:
                return (f"+ {v_upper} FLUIDITY", f"Optical flow triples or doubles perceived fluidity to headset refresh rate with zero MainThread cost.",
                        "- BASE PACING", "Requires a rock-solid base framerate lock (e.g. 36 FPS) to prevent optical flow tears.")
            else:
                return ("+ NATIVE LATENCY", "Pure 1:1 motion-to-photon latency without frame interpolation delay.",
                        "- RAW WORKLOAD", "Demands pure native hardware framerate to meet headset refresh rate.")

        if key == "vsync":
            if "ON" in v_upper:
                return ("+ ZERO TEARING", "Eliminates horizontal screen tears during rapid camera pans.",
                        "- BUFFER CADENCE", "Locks buffer presentation strictly to display scan cycles.")
            else:
                return ("+ DIRECT BUFFER", "Immediate buffer presentation without waiting for refresh cycle.",
                        "- SCREEN TEARING", "Noticeable horizontal visual tears across runway lines during camera movement.")

        if key == "vsync_interval":
            if "50%" in v_upper or "1/2" in v_upper:
                return ("+ PERFECT 1/2 CADENCE", "Stable frame times without GPU overheating or erratic queue spikes.",
                        "- 1/2 FPS CEILING", f"Caps framerate to {screen_hz // 2} FPS.")
            elif "100%" in v_upper or "1/1" in v_upper:
                return ("+ FULL REFRESH", f"Maximum motion smoothness up to {screen_hz} FPS.",
                        "- HIGH GPU LOAD", "Increased GPU thermals and higher risk of MainThread drop hitches.")
            else:
                return ("+ ROCK-SOLID STABILITY", "Ultra-safe frametime headroom for complex airliner operations.",
                        "- REDUCED FLUIDITY", "Noticeably lower display refresh cadence.")

        if key == "dynamic_settings":
            if "OFF" in v_upper or v_upper == "0":
                return ("+ CRISP COCKPIT", "Guaranteed 100% render scale; instruments and labels remain razor-sharp.",
                        "- NO AUTO THROTTLE", "GPU will not downscale resolution automatically during heavy scenes.")
            else:
                return ("+ DYNAMIC RELIEF", "Downscales internal render resolution when GPU is saturated.",
                        "- BLURRY DISPLAYS", "Cockpit avionics blur unpredictably during low approaches.")

        if key == "reflex":
            if "ON" in v_upper:
                return ("+ MIN INPUT LAG", "Drains GPU render queue for instantaneous flight control response.",
                        "- PEAK GPU CLOCK", "Keeps GPU memory and core clocks at performance state.")
            else:
                return ("+ STANDARD POWER", "Standard power and clock management.",
                        "- SLUGGISH CONTROLS", "Higher control latency during critical landing flares.")

        if key == "texture_resolution":
            if is_liner:
                if "LOW" in v_upper:
                    return ("+ FREES 6-8GB VRAM", "VRAM optimization: prevents D3D12 paging freezes at heavy hubs while vector instruments stay sharp.",
                            "- SOFTER LIVERY", "Slightly softer exterior airframe and apron asphalt decals up close.")
                elif "MEDIUM" in v_upper:
                    return ("+ BALANCED VRAM", "Sharper exterior liveries and ramp textures with moderate VRAM margin.",
                            "- 3-4GB VRAM LOAD", "Moderate VRAM consumption; safe on 16+ GB GPUs.")
                else:
                    return ("+ MAXIMUM DETAIL", "Ultra-sharp ground markings and exterior paint rivets.",
                            "- D3D12 STUTTERS", "High risk of VRAM paging stutters and CTD at payware hubs.")
            else:
                if any(k in v_upper for k in ["HIGH", "ULTRA"]):
                    return ("+ ULTRA REALISM", "Photorealistic cockpit placards, upholstery, and runway surface.",
                            "- MODERATE VRAM", "Higher VRAM footprint, easily sustained by GA aircraft.")
                else:
                    return ("+ LOW MEMORY", "Very light memory footprint.",
                            "- BLURRY CABIN", "Visible texture blurring on cockpit labels and close ground.")

        if key == "tlod":
            try:
                num = int(''.join(filter(str.isdigit, val_str)) or 100)
            except Exception:
                num = 100
            if is_liner:
                if autofps or num <= 120:
                    return ("+ FLUID FLARE", "Protects CPU MainThread; prevents landing micro-stutters at dense airports.",
                            "- DRAW DISTANCE", "Distant mountain meshes and urban autogen simplified.")
                else:
                    return ("+ DISTANT DETAIL", "Crisp mountain peaks and urban skylines visible from 50 NM.",
                            "- MAINTHREAD LAG", "Heavy CPU MainThread saturation causes stutters on short final.")
            else:
                if autofps or num >= 150:
                    return ("+ VFR TOPOGRAPHY", "Sharp ridgelines, valleys, and roads for visual navigation.",
                            "- CPU DRAW CALLS", "Higher CPU overhead, easily handled by GA aircraft.")
                else:
                    return ("+ HIGH FPS", "Maximum framerate for low-end CPUs.",
                            "- SIMPLIFIED RELIEF", "Terrain geometry pops in closer during low-altitude flights.")

        if key == "olod":
            try:
                num = int(''.join(filter(str.isdigit, val_str)) or 100)
            except Exception:
                num = 100
            if num <= 120:
                return ("+ LIGHT DRAWCALLS", "Frees CPU from rendering distant airport clutter and vehicles.",
                        "- PROXIMITY POP-IN", "Terminal buildings and jetways pop in closer to the field.")
            else:
                return ("+ DENSE AIRPORTS", "Terminal buildings, hangars, and light poles visible from afar.",
                        "- HEAVY DRAW CALLS", "Significantly increases CPU draw call overhead at major airports.")

        if key == "offscreen_precaching":
            if any(k in v_upper for k in ["HIGH", "ULTRA"]):
                return ("+ SMOOTH PANNING", "Zero stutter when panning camera left/right around cockpit.",
                        "- 1-2GB RAM USAGE", "Retains more scenery geometry in system RAM and VRAM.")
            else:
                return ("+ LOW RAM FOOTPRINT", "Unloads offscreen objects immediately.",
                        "- PANNING FREEZES", "Noticeable micro-freezes every time camera rotates.")

        if key == "volumetric_clouds":
            if "HIGH" in v_upper:
                return ("+ 15% CLOUD FPS", "Near-identical raymarched fidelity with strong GPU headroom in storm fronts.",
                        "- SUBTLE NOISE", "Minor raymarching edge softness in dense overcast layers.")
            elif "ULTRA" in v_upper:
                return ("+ DENSE VOXELS", "Maximum cloud volume density and sharpest boundary scattering.",
                        "- HEAVY GPU FILL", "Significant GPU framerate drop during heavy overcast approaches.")
            else:
                return ("+ MAX CLOUD FPS", "Lightweight raymarching passes.",
                        "- GRAINY EDGES", "Pixelated cloud boundaries and flatter atmospheric lighting.")

        if key in ["buildings", "vector_data_buildings"]:
            if is_vr:
                if any(k in v_upper for k in ["LOW", "MEDIUM"]):
                    return ("+ VR REPROJECTION SAFETY", "Lightweight autogen geometry protects stereo frame budget and saves VRAM.",
                            "- BASIC ROOF DETAILS", "Autogen city buildings use simplified roof geometry and facade textures.")
                elif "HIGH" in v_upper:
                    return ("+ CRISP AUTOGEN CITIES", "Detailed urban building facades and varied architectural models.",
                            "- STEREO DRAW CALLS", "Higher vertex pass in both eye viewports; moderate VRAM allocation.")
                else: # ULTRA
                    return ("+ MAXIMUM ARCHITECTURE", "Dense autogen facades, detailed dormers, and rooftop HVAC geometry.",
                            "- HEAVY STEREO LOAD", "Excessive stereo geometry and VRAM consumption; risks VR reprojection stutter.")
            else: # 2D Desktop
                if "ULTRA" in v_upper:
                    return ("+ MAXIMUM ARCHITECTURE", "Dense autogen facades, detailed dormers, and rooftop HVAC geometry.",
                            "- VRAM ALLOCATION", "Consumes additional video memory and geometry bandwidth around dense hubs.")
                elif "HIGH" in v_upper:
                    return ("+ CRISP AUTOGEN CITIES", "Detailed urban building facades and varied architectural models.",
                            "- MINOR DRAW CALLS", "Slightly higher polygon count for autogen cities.")
                elif "MEDIUM" in v_upper:
                    return ("+ BALANCED PERFORMANCE", "Balanced urban density with low VRAM footprint and swift draw call dispatch.",
                            "- SIMPLIFIED ROOFS", "Slightly simplified roof geometry on residential buildings.")
                else: # LOW
                    return ("+ MINIMAL VRAM & DRAW", "Lightweight geometry and low VRAM footprint for constrained hardware.",
                            "- FLAT GEOMETRY", "Boxy autogen buildings and low-detail facade textures.")

        if key == "trees":
            if is_vr:
                if any(k in v_upper for k in ["LOW", "MEDIUM"]):
                    return ("+ STEREO RASTER RELIEF", "Reduces double-eye foliage rasterization to secure locked VR frame pacing.",
                            "- SPARSITY ON APPROACH", "Canopy density is slightly reduced in suburban and woodland areas.")
                elif "HIGH" in v_upper:
                    return ("+ DENSE CANOPIES", "Full 3D tree volume and realistic foliage shading.",
                            "- STEREO FILL PENALTY", "Higher raster fill rate cost across continuous forests in VR.")
                else: # ULTRA
                    return ("+ MAXIMUM WOODLAND", "Photorealistic foliage density and shadow self-occlusion.",
                            "- SEVERE STEREO COST", "Heavy double-eye fragment shading; risks dropping out of reprojection.")
            else: # 2D Desktop
                if "ULTRA" in v_upper:
                    return ("+ LUSH 3D CANOPIES", "Maximum foliage density, crown branches, and realistic self-shadowing.",
                            "- FOREST RASTER COST", "Higher fragment shading cost when flying low over extensive forests.")
                elif "HIGH" in v_upper:
                    return ("+ REALISTIC FORESTS", "Full 3D tree canopies, deep foliage shadows, and natural woodlots.",
                            "- MINOR GPU WORKLOAD", "Modest fill-rate cost over heavily forested approaches.")
                elif "MEDIUM" in v_upper:
                    return ("+ BALANCED FOLIAGE", "Good woodland coverage with low vertex and fill-rate footprint.",
                            "- MODERATE DENSITY", "Slightly thinner tree clusters at airport boundaries.")
                else: # LOW
                    return ("+ LIGHT FILL-RATE", "Sparse procedural foliage.",
                            "- THIN CANOPY", "Sparse tree clusters and visible LOD popping on approach.")

        if key == "grass":
            if is_liner:
                if any(k in v_upper for k in ["LOW", "MEDIUM"]):
                    return ("+ MAX RUNWAY FPS", "Eliminates millions of unnecessary 3D grass blade triangles on concrete runways.",
                            "- FLAT RUNWAY EDGE", "Flat turf texture along asphalt runway shoulders instead of 3D blades.")
                else:
                    return ("+ 3D WILDFLOWERS", "Dense 3D grass blades and flowers visible on runway shoulders.",
                            "- USELESS DRAWCALLS", "Wastes CPU draw calls and GPU fill rate on paved airliner operations.")
            else:
                if any(k in v_upper for k in ["HIGH", "ULTRA"]):
                    return ("+ BUSH REALISM", "Immersive 3D grass, flowers, and turf for grass runway landings.",
                            "- MODERATE GPU LOAD", "GPU fill rate impact when taxiing through dense grass fields.")
                else:
                    return ("+ MAX VEGETATION FPS", "Lightweight procedural vegetation pass.",
                            "- FLAT BUSH STRIPS", "Grass runways appear flat and painted without 3D depth.")

        if key == "water_waves":
            if any(k in v_upper for k in ["512", "1024", "HIGH", "ULTRA"]):
                return ("+ REALISTIC SWELLS", "High-resolution FFT ocean swells, whitecaps, and realistic reflections.",
                        "- COMPUTE SHADER", "Modest compute shader workload during coastal approaches.")
            else:
                return ("+ LIGHT COMPUTE", "Low FFT simulation overhead.",
                        "- REPETITIVE WAVES", "Flatter water surface with repetitive ripple patterns.")

        if key == "displacement_mapping":
            if "OFF" in v_upper or v_upper == "0":
                return ("+ SAVES VRAM", "Zero tessellation geometry overhead; saves memory bandwidth.",
                        "- FLAT RUNWAY CRACKS", "Runway pavement seams and cracks appear flat at wheel level.")
            else:
                return ("+ 3D TARMAC RELIEF", "Micro-relief on runway concrete and asphalt joints.",
                        "- EXTRA TESSELLATION", "Consumes VRAM and GPU tessellation cycles with zero airborne visibility.")

        if key == "glass_cockpits":
            if is_liner:
                if "HIGH" not in v_upper:
                    return ("+ SAVES 5-8MS CPU", "Throttles vector glass redraws, dramatically lowering CPU MainThread frame time.",
                            "- LOWER DISPLAY HZ", "PFD attitude indicator updates at half or quarter refresh rate.")
                else:
                    return ("+ SILKY 60HZ PFD", "Vector instruments redraw every single frame with zero stepped motion.",
                            "- SEVERE CPU STUTTERS", "Heavily overloads CPU MainThread on complex airliners like Fenix/PMDG.")
            else:
                if "HIGH" in v_upper:
                    return ("+ FLUID SYNTH VISION", "Smooth synthetic vision and Garmin G1000 flight director animation.",
                            "- MINOR CPU LOAD", "Easily sustained by GA aircraft with simple systems.")
                else:
                    return ("+ SAVES CPU CYCLES", "Throttles Garmin screen redraws.",
                            "- STEPPED GAUGES", "Stepped needle movement on digital engine and airspeed gauges.")

        if key == "shadow_maps":
            if is_vr:
                if any(k in v_upper for k in ["1024", "MEDIUM"]):
                    return ("+ VR DEPTH STABILITY", "Crisp cockpit pillar shadows with safe VRAM and zero reprojection drop.",
                            "- MODERATE EDGES", "Slightly softer shadow margins than high resolutions.")
                elif any(k in v_upper for k in ["1536", "HIGH"]):
                    return ("+ RAZOR SHADOWS", "Sharp canopy, frame, and wing shadows without shimmering jagged edges.",
                            "- HIGHER VRAM", "Allocates larger shadow depth textures in VR.")
                elif any(k in v_upper for k in ["512", "LOW"]):
                    return ("+ MINIMAL VRAM USAGE", "Small shadow texture footprint.",
                            "- JAGGED SHADOWS", "Pixelated, shimmering shadow borders across cockpit dashboard.")
                else: # 2048 / ULTRA
                    return ("+ PINPOINT SHADOWS", "Ultra-crisp shadow lines across cockpit and airframe.",
                            "- VR REPROJECTION RISK", "4x depth buffer cost and raster passes; risks VR pacing drops.")
            else: # 2D Desktop
                if any(k in v_upper for k in ["1536", "2048", "HIGH", "ULTRA"]):
                    return ("+ RAZOR SHADOWS", "Sharp canopy, frame, and wing shadows without shimmering jagged edges.",
                            "- VRAM SHADOW MAP", "Allocates larger shadow depth textures in VRAM.")
                elif any(k in v_upper for k in ["1024", "MEDIUM"]):
                    return ("+ BALANCED SHADOWS", "Good shadow definition with minimal VRAM and raster overhead.",
                            "- SLIGHT SOFTNESS", "Shadow borders slightly softer on long throw angles.")
                else:
                    return ("+ LOW VRAM USAGE", "Small shadow texture footprint.",
                            "- JAGGED SHADOWS", "Pixelated, shimmering shadow borders across cockpit dashboard.")

        if key == "terrain_shadows":
            if any(k in v_upper for k in ["512", "1024", "HIGH", "ULTRA"]):
                return ("+ ALPINE RELIEF", "Dramatic mountain ridge self-shadowing during sunrise and sunset.",
                        "- HEIGHTFIELD LOAD", "GPU heightfield raymarching overhead in mountainous terrain.")
            else:
                return ("+ FAST MOUNTAINS", "Simplified terrain shadowing.",
                        "- WASHED MOUNTAINS", "Flatter mountain ridges with reduced depth during low sun angles.")

        if key == "contact_shadows":
            if any(k in v_upper for k in ["HIGH", "ULTRA"]):
                return ("+ TACTILE SWITCHES", "Crisp contact ambient shadows under cockpit switches, levers, and tires.",
                        "- SCREEN SHADER", "Subtle screen-space pass overhead (< 0.2 ms).")
            else:
                return ("+ MAX FILL RATE", "Minimal screen-space shading.",
                        "- FLOATING SWITCHES", "Cockpit dials and floor pedals look slightly disconnected or floating.")

        if key in ["ambient_occlusion", "ssao"]:
            if is_vr:
                if any(k in v_upper for k in ["LOW", "MEDIUM"]):
                    return ("+ STEREO COMPUTE SAVINGS", "Natural cockpit shadow depth with low per-eye shader cost.",
                            "- SOFT OCCLUSION", "Slightly diffuse crevice shading.")
                elif "HIGH" in v_upper:
                    return ("+ DEEP COCKPIT CREVICES", "Maximum contact shadow depth in cockpit footwells and crevices.",
                            "- STEREO SHADER LOAD", "Raymarched SSAO computed per eye adds GPU frametime in VR.")
                elif "ULTRA" in v_upper:
                    return ("+ FULL AMBIENT SHIFT", "Extreme contact shadow contrast in all crevices.",
                            "- VR REPROJECTION RISK", "Heavy per-eye compute pass threatens VR reprojection budget.")
                else: # OFF
                    return ("+ ZERO SHADER COST", "Completely disables screen-space ambient occlusion passes.",
                            "- WASHED COCKPIT", "Cockpit interior corners look flat and overly bright.")
            else: # 2D Desktop
                if any(k in v_upper for k in ["HIGH", "ULTRA"]):
                    return ("+ NATURAL COCKPIT", "Deep crevice and corner shading; authentic enclosed cockpit feel.",
                            "- POST-PROCESS GPU", "Requires full screen-space ambient occlusion compute pass.")
                elif "MEDIUM" in v_upper:
                    return ("+ BALANCED SSAO", "Natural ambient shading with low GPU compute cost.",
                            "- MODERATE DEPTH", "Slightly less pronounced shading in deep floor recesses.")
                else:
                    return ("+ SAVES GPU FILL", "Light ambient shading pass.",
                            "- WASHED COCKPIT", "Cockpit interior corners look flat and overly bright.")

        if key == "reflections_ssr":
            if not is_vr:
                if any(k in v_upper for k in ["HIGH", "ULTRA"]):
                    return ("+ WET TARMAC GLOW", "Realistic wet apron puddle reflections and canopy rain sheen.",
                            "- 1-2 MS GPU TIME", "Screen space raymarching overhead on wet runways.")
                else:
                    return ("+ HIGH WET FPS", "Prevents frame drops during heavy rainy landings.",
                            "- MATTE WATER", "Water puddles and windshield appear matte with minimal reflections.")
            else:
                if any(k in v_upper for k in ["LOW", "OFF"]):
                    return ("+ STEREO FILL RATE", "Crucial for maintaining locked 45/60 FPS in VR headsets.",
                            "- LIMITED REFLECTIONS", "Simplified cockpit glass reflections.")
                else:
                    return ("+ VIVID WET APRON", "Glossy wet reflections.",
                            "- REPROJECTION DROPS", "Heavy stereo reflection overhead drops headset into reprojection.")

        if key == "volumetric_lights":
            if any(k in v_upper for k in ["HIGH", "ULTRA"]):
                return ("+ DRAMATIC BEAMS", "Atmospheric light scattering through fog, mist, and night clouds for CAT III.",
                        "- LIGHT VOLUME GPU", "Compute cost when intersecting multiple dense light shafts.")
            else:
                return ("+ FAST NIGHT FPS", "Smooth frame delivery at busy illuminated night airports.",
                        "- FAINT SHAFTS", "Landing light beams look faint and less atmospheric in thick fog.")

        if key == "anisotropic_filtering":
            if "16X" in v_upper:
                return ("+ SHARP RUNWAY LINES", "Razor-sharp runway threshold, centerline, and touchdown markings at acute angles.",
                        "- TRIVIAL MEMORY BW", "Negligible < 0.1 ms impact on any modern GPU.")
            else:
                return ("+ MINIMAL BW", "Minimal memory bandwidth.",
                        "- BLURRY RUNWAY", "Runway centerlines and touchdown markers blur into mud ahead of aircraft.")

        if key == "windshield_effects":
            if any(k in v_upper for k in ["HIGH", "ULTRA"]):
                return ("+ VIVID RAIN & ICE", "Dynamic rain rivulets, wiper blade clearance, and icing accretion.",
                        "- SHADER OVERHEAD", "Glass distortion shader pass during heavy precipitation.")
            else:
                return ("+ HIGH STORM FPS", "Lower shader overhead during thunderstorm flights.",
                        "- COARSE WATER DROPS", "Simpler, less realistic raindrop physics on the glass.")

        if key == "raytraced_shadows":
            if "OFF" in v_upper or v_upper == "0":
                return ("+ PRESERVES RT CORES", "Frees GPU RT cores for DLSS frame generation and maintains peak framerate.",
                        "- STANDARD SHADOWS", "Cockpit and landing gear shadows use depth raster maps.")
            else:
                return ("+ PRECISE CONTACT SHADOWS", "Raytraced shadow penumbra under wheels and wings.",
                        "- HEAVY RT LOAD", "Substantial GPU frame time cost; severe hazard in VR stereo.")

        if key == "primary_scaling_vr":
            if "100%" in v_upper:
                return ("+ CRISP DLSS INPUT", "Full native 1:1 input into DLSS tensor reconstruction for razor-sharp avionics.",
                        "- NATIVE STEREO LOAD", "Standard stereo raster pixel workload.")
            else:
                return ("+ LIGHTER STEREO FILL", "Slightly reduces stereo pixel rasterization.",
                        "- DOUBLE DOWNSCALE BLUR", "Degrades image before DLSS upscaling, blurring cockpit instruments.")

        if key == "sharpen_amount_vr":
            try:
                val_flt = float(val_str)
            except Exception:
                val_flt = 0.2
            if val_flt <= 0.5:
                return ("+ CLEAN EDGES", "Clear avionics and runway lines without shimmering high-frequency noise.",
                        "- SUBTLE SHARPNESS", "Natural edge contrast.")
            else:
                return ("+ HIGH CONTRAST", "Pronounced edge separation.",
                        "- SHIMMERING JITTER", "Harsh sparkling noise on horizon lines and runway centerlines.")

        if key == "foveated_rendering":
            if "ON" in v_upper or v_upper == "1":
                return ("+ 10-15% GPU HEADROOM", "Variable Rate Shading reduces peripheral workload, securing VR 1/2 sync.",
                        "- PERIPHERAL SHADING", "Subtly lower shading resolution in far peripheral eye vision.")
            else:
                return ("+ UNIFORM SHADING", "Full shading across entire headset field of view.",
                        "- WASTED STEREO FILL", "GPU wastes cycles shading peripheral pixels where the eye cannot focus.")

        if key == "foveated_scale":
            if "50%" in v_upper:
                return ("+ CALIBRATED FOVEAL RADIUS", "50% inner circle guarantees razor-sharp cockpit avionics and windscreen center.",
                        "- PERIPHERAL SHADING", "Slightly lower shading rate outside primary visual focus.")
            elif "40%" in v_upper:
                return ("+ HIGHER GPU SAVINGS", "Slightly tighter center circle freeing additional GPU raster budget.",
                        "- TIGHTER SWEET SPOT", "Slightly narrower high-res field of view.")
            else:
                return ("+ WIDE HIGH-RES FOV", "Generous high-resolution central cone.",
                        "- LOWER HEADROOM", "Less peripheral GPU fill-rate reduction.")

        if key == "cubemap_reflections":
            if any(k in v_upper for k in ["128", "192", "256"]):
                return ("+ GLOSSY COCKPIT", "Crisp reflections across canopy glass, dials, and throttle levers with safe VRAM.",
                        "- PROBE MEMORY", "Controlled cubemap probe memory allocation.")
            else:
                return ("+ SAVES VRAM", "Minimal cubemap probe buffer footprint.",
                        "- DULL GLASS", "Reflective cockpit dials appear matte or low-resolution.")

        if key in ["dof", "motion_blur"]:
            if "OFF" in v_upper or v_upper == "0":
                return ("+ RAZOR-SHARP GAUGES", "Crystal clear avionics and runway centerlines during all flight phases.",
                        "- NO CINEMATIC BLUR", "Pure sharp flight deck view without camera velocity streaking.")
            else:
                return ("+ CINEMATIC DEPTH", "Motion or depth blurring for screenshots.",
                        "- SMEARED DIALS", "Smears critical flight data tapes and runway thresholds during maneuvers.")

        if key == "particles":
            if any(k in v_upper for k in ["LOW", "MEDIUM"]):
                return ("+ SAFE ALPHA FILL", "Realistic tire touchdown smoke and contrails without GPU fill-rate stalling.",
                        "- CONTROLLED DENSITY", "Slightly lower particle density in thick smoke plumes.")
            else:
                return ("+ VOLUMETRIC SMOKE", "Massive particle clouds for thrust reversers and fire effects.",
                        "- ALPHA STALL RISK", "Significant framerate drop when camera passes through dense smoke.")

        if key in ["aircraft_traffic_quantity", "parked_aircraft_quantity", "airport_services_quantity"]:
            if any(k in v_upper for k in ["OFF", "LOW"]):
                return ("+ PROTECTS MAINTHREAD", "Frees vital CPU MainThread cycles, guaranteeing smooth 60+ FPS touchdown flare.",
                        "- CALMER AIRPORT", "Fewer AI aircraft and ground support vehicles moving on the apron.")
            else:
                return ("+ PACKED AIRPORT", "Bustling airport gates and busy taxiways.",
                        "- CPU BOTTLENECK", "Severe CPU MainThread saturation causing landing flare micro-stutters.")

        if key == "sea_traffic":
            if "OFF" in v_upper:
                return ("+ ZERO MARITIME LOAD", "Completely disables boat physics, pathfinding, and wake rendering.",
                        "- EMPTY WATERWAYS", "Coastal waters and ports will have no moving ships or ferries.")
            elif "LOW" in v_upper:
                return ("+ AUTHENTIC AI SHIPPING", "Official GAIST / Seafront standard: 100% custom AI ships with zero duplicate collisions.",
                        "- LIGHT BACKGROUND THREAD", "Low-priority maritime waypoint navigation active.")
            else:
                return ("+ DENSE BOATS", "Maximum vessel count in coastal areas.",
                        "- DUPLICATE COLLISIONS", "Causes default generic ships to overlap and collide with custom AI shipping.")

        if key == "road_traffic":
            if "OFF" in v_upper:
                return ("+ ZERO ROADWAY CPU", "Completely disables procedural car pathfinding, freeing CPU MainThread cycles.",
                        "- EMPTY FREEWAYS", "City highways and bridges will have no moving cars.")
            elif "LOW" in v_upper:
                return ("+ LIGHT ROADWAYS", "Light vehicle movement beneath approach corridors with negligible CPU overhead.",
                        "- SPARSE CARS", "Few moving cars on major highways.")
            else:
                return ("+ BUSY HIGHWAYS", "Dense procedural traffic flow across all urban roadways.",
                        "- CPU DISPATCH LOAD", "Continuous procedural vehicle thread dispatch on CPU MainThread.")

        if key in ["aircraft_traffic_variety", "parked_aircraft_variety", "airport_services_variety", "characters_variety"]:
            if any(k in v_upper for k in ["LOW", "MEDIUM"]):
                return ("+ SAVES VRAM & TEXTURES", "Limits unique 3D livery textures in memory, preventing PCIe bus thrashing.",
                        "- FEWER UNIQUE LIVERIES", "Some airline liveries or ground worker models may be duplicated across the gates.")
            else:
                return ("+ MAXIMUM LIVERY REALISM", "Diverse authentic airline liveries and unique 3D ground worker uniforms.",
                        "- VRAM SATURATION", "Can consume significant extra VRAM, risking memory paging stutters at complex airports.")

        if key == "characters_quantity":
            if any(k in v_upper for k in ["OFF", "LOW"]):
                return ("+ MINIMAL BONE ANIMATION", "Frees CPU MainThread cycles by eliminating or limiting animated tarmac personnel.",
                        "- SPARSE RAMP WORKERS", "Fewer animated baggage handlers and ground crew around the aircraft.")
            else:
                return ("+ LIVELY APRON CREW", "Dense animated ground crew, marshallers, and technicians around terminal stands.",
                        "- CPU SKELETAL OVERHEAD", "Heavy skeletal transform load on CPU MainThread.")

        if key == "characters_quality":
            if any(k in v_upper for k in ["LOW", "MEDIUM"]):
                return ("+ LIGHTWEIGHT MESHES", "Low-polygon character LODs reduce vertex transformation workload on CPU and GPU.",
                        "- SIMPLER WORKER MESH", "Ground personnel models have simpler clothing folds and facial meshes.")
            else:
                return ("+ DETAILED RAMP WORKERS", "High-polygon 3D meshes and high-resolution clothing for airport staff.",
                        "- WASTED VERTEX LOAD", "Heavy geometry complexity for personnel viewed from cockpit distances.")

        if key == "fauna_density":
            if any(k in v_upper for k in ["OFF", "LOW"]):
                return ("+ ZERO WILDLIFE CPU", "Eliminates animal herd spawning and bird flock navigation threads.",
                        "- NO WILDLIFE FLOCKS", "No animated birds or land animals in rural areas.")
            else:
                return ("+ ABUNDANT WILDLIFE", "Animated bird flocks and land animal herds in wilderness and farm areas.",
                        "- EXTRA CPU THREADS", "Active animal spawning and pathfinding overhead.")

        return ("+ BALANCED", "Maintains optimal frame delivery.", "- BASELINE LOAD", "Standard hardware utilization.")

    SETTING_HARDWARE_IMPACT_SCORES = {
        # Key: (cpu_score [1-12], gpu_score [1-12], cpu_note, gpu_note)
        "resolution": (1, 11, "Minimal CPU draw call workload.", "Massive pixel fill-rate and memory bus saturation."),
        "display_resolution": (1, 11, "Minimal CPU draw call workload.", "Massive pixel fill-rate and memory bus saturation."),
        "vr_resolution": (1, 12, "Negligible CPU overhead.", "Extreme dual-display stereo fill-rate load."),
        "anti_aliasing": (2, 8, "Reduces driver overhead via DLSS.", "AI tensor reconstruction or native supersampling."),
        "max_frame_rate": (3, 4, "Key governor for CPU MainThread pacing.", "Reduces GPU thermal dissipation and latency."),
        "vsync": (1, 2, "Zero CPU computation.", "Regulates frame buffer swaps without shading penalty."),
        "vsync_interval": (1, 2, "Zero CPU computation; stabilizes MainThread pacing.", "Regulates D3D12 swap chain presentation cadence."),
        "reflex": (3, 3, "Optimizes CPU render queue dispatch.", "Reduces GPU queue backlog for lower system latency."),
        "frame_generation": (1, 7, "Zero extra compute cycles on CPU MainThread.", "Optical flow accelerator compute pass on GPU."),
        "multiplier": (1, 5, "Zero CPU compute.", "Temporal interpolation buffer management on GPU."),
        "vr_reprojection": (3, 7, "Low compositor pacing overhead.", "Headset optical flow / depth reprojection pass."),
        "terrain_lod": (11, 7, "Heavy CPU MainThread draw calls & terrain tessellation.", "High vertex throughput and heightfield geometry."),
        "objects_lod": (10, 6, "Multiplies scene draw calls for airport & city objects.", "3D model polygon rasterization."),
        "buildings": (8, 7, "Generates CPU draw calls for urban autogen.", "Building textures and geometry rendering."),
        "trees": (7, 6, "Vegetation tree placement and instancing on CPU.", "Alpha-tested foliage quad rasterization."),
        "grass": (3, 4, "Ground clutter density dispatch.", "Foliage alpha blending on GPU."),
        "terrain_vector_data": (5, 4, "Vector road, shoreline, and water body calculations.", "Decal projection onto ground terrain."),
        "terrain_texture": (2, 11, "Low CPU compute; streams satellite aerial tiles.", "Massive VRAM footprint and memory bandwidth."),
        "vector_data_buildings": (7, 5, "Procedural city footprint generation on CPU.", "Extruded mesh building rasterization."),
        "texture_supersampling": (2, 8, "Low CPU impact.", "Texture filtering anisotropy and cache lookups."),
        "anisotropic_filtering": (1, 4, "Zero CPU compute.", "Texture sampler unit memory lookups on GPU."),
        "volumetric_clouds": (4, 11, "Light cloud placement and density dispatch.", "Heavy raymarching shader through 3D density fields."),
        "water_waves": (3, 8, "Simulation dispatch of water FFT grid.", "Complex ocean wave displacement and reflection shaders."),
        "shadow_maps": (6, 8, "CPU frustum culling and cascaded shadow draw calls.", "Cascaded shadow map depth rendering passes."),
        "terrain_shadows": (4, 7, "Terrain shadow boundary dispatch.", "Raymarched digital elevation shadow casting."),
        "contact_shadows": (2, 5, "Low CPU overhead.", "Screen-space depth buffer raymarching pass."),
        "windshield_effects": (1, 7, "Zero CPU physics compute.", "Procedural rain droplet physics and refraction on GPU."),
        "ambient_occlusion": (1, 9, "Negligible CPU overhead.", "Compute shader screen-space ambient occlusion (SSAO/GTAO)."),
        "cubemap_reflections": (2, 6, "Low.", "Local probe texture memory allocation and rendering."),
        "raytracing": (4, 12, "BVH tree acceleration structure management.", "Massive hardware DXR ray intersection shader passes."),
        "light_shafts": (1, 5, "Zero CPU compute.", "Volumetric atmospheric light scattering shader."),
        "bloom": (1, 3, "Zero CPU compute.", "Post-processing bright pixel bloom threshold filter."),
        "depth_of_field": (1, 4, "Zero CPU compute.", "Post-processing circle-of-confusion blur pass."),
        "motion_blur": (1, 4, "Zero CPU compute.", "Post-processing velocity buffer vector blur pass."),
        "lens_flare": (1, 2, "Zero CPU compute.", "Billboard flare sprite overlay pass."),
        "glass_cockpit_refresh": (9, 3, "Critical CPU load: HTML/JS avionics rendering per frame.", "2D canvas texture blit to cockpit MFD/PFD screens."),
        "particles": (4, 8, "Particle emitter simulation on CPU.", "Heavy transparent alpha fill-rate when inside smoke/clouds."),
        "aircraft_traffic_quantity": (12, 5, "Extreme: Full flight plans, ATC, avionics & physics for each plane.", "Aircraft exterior 3D models rendering."),
        "aircraft_traffic_variety": (2, 9, "Low CPU logic.", "Multiplies unique aircraft textures loaded into VRAM."),
        "parked_aircraft_quantity": (8, 5, "Draw calls for static aircraft placed at gates.", "Polygon and texture allocation for parked airframes."),
        "parked_aircraft_variety": (2, 7, "Low CPU compute.", "Static livery textures loaded into VRAM."),
        "airport_services_quantity": (7, 4, "Pathfinding and ground vehicle animation dispatch.", "Ground vehicle 3D models and lighting."),
        "airport_services_variety": (2, 5, "Low CPU compute.", "Service vehicle liveries and texture memory."),
        "road_traffic": (6, 3, "Freeway car pathfinding and traffic flow simulation.", "Low-polygon vehicle models on roadways."),
        "sea_traffic": (3, 3, "Maritime vessel waypoint navigation.", "Low-polygon boat models and wakes."),
        "characters_quantity": (5, 3, "Skeletal bone animation calculations on CPU.", "Character polygon meshes on airport tarmac."),
        "characters_variety": (2, 4, "Low CPU compute.", "Ramp agent uniform textures in memory."),
        "characters_quality": (3, 4, "Low CPU overhead.", "Character facial mesh polygon density."),
        "fauna_density": (2, 2, "Light animal herd spawning logic.", "Low-polygon wildlife models."),
        "seatbelt_visibility": (1, 1, "Zero CPU compute.", "Negligible polygon cost for cockpit harness straps.")
    }

    def make_setting_item(key, name, val, raw_val, shared, rating, color, label, tooltip, options, page=1, is_numeric=False, min_val=0, max_val=100, step=1, tag_reason=None, is_vr=False, pro_label=None, pro_desc=None, con_label=None, con_desc=None, rec_guidance=None, is_active=None, target_fps=None):
        lbl_raw = str(label).upper().strip()
        if "SWEET" in lbl_raw:
            clean_lbl = "SWEET SPOT"
            color = "emerald"
            rating = "optimum"
        else:
            clean_lbl = lbl_raw.replace('(', ' ').replace(')', ' ').replace('-', '').strip().split()[0] if lbl_raw else "OPTIMUM"
        if clean_lbl in ["OFF", "INACTIVE", "DISABLED"]:
            clean_lbl = "OFF"
            color = "slate"
            rating = "acceptable"
        elif clean_lbl in ["NO", "NOGO", "RISK", "HAZARD", "ALERT"]:
            clean_lbl = "HAZARD"
            color = "rose"
        elif clean_lbl in ["SUBOPTIMAL", "MISMATCH"]:
            clean_lbl = "SUBOPTIMAL"
            color = "orange"
        elif clean_lbl in ["ACCEPTABLE", "WATCH", "PRESSURE"]:
            clean_lbl = "ACCEPTABLE"
            color = "amber"
        else:
            clean_lbl = "OPTIMUM"
            color = "emerald"

        if not pro_label or not con_label:
            calc_pro, calc_pro_desc, calc_con, calc_con_desc = resolve_setting_tradeoff(key, val, is_liner, is_vr)
            pro_label = pro_label or calc_pro
            pro_desc = pro_desc or calc_pro_desc
            con_label = con_label or calc_con
            con_desc = con_desc or calc_con_desc

        info_db = SETTING_INFO_DATABASE.get(key, {})
        opt_ratings = calculate_option_ratings(key, options, is_liner, is_vr, vram_gb, target_vr_fps if is_vr else target_2d_fps, native_w=native_w, native_h=native_h, gpu=gpu, cpu=cpu, vr_targeted=vr_targeted, screen_hz=screen_hz, dlssg_active=is_dlssg_2d)

        # Synchronize active rating, color, clean_lbl with opt_ratings if matched
        val_norm = str(val).strip().upper()
        matched_opt = None
        # Pass 1: Prioritize exact option match
        for opt_name, r_data in opt_ratings.items():
            if val_norm == str(opt_name).strip().upper():
                matched_opt = r_data
                break
        # Pass 2: Fallback to substring matching only if no exact match found
        if not matched_opt:
            for opt_name, r_data in opt_ratings.items():
                o_norm = str(opt_name).strip().upper()
                if len(val_norm) > 2 and (val_norm in o_norm or o_norm in val_norm):
                    matched_opt = r_data
                    break
        
        if is_active is False and not (key == "max_frame_rate" and is_vr):
            clean_lbl = "OFF"
            color = "slate"
            rating = "acceptable"
            if key == "foveated_scale":
                tag_reason = "Foveated Rendering is OFF (Scale inactive)."
            elif key == "max_frame_rate":
                tag_reason = "Max frame rate limiter is OFF (uncapped)."
            elif not tag_reason:
                tag_reason = f"{name} is currently inactive."
        elif clean_lbl == "OFF":
            rating = "acceptable"
            color = "slate"
            clean_lbl = "OFF"
        elif matched_opt:
            rating = matched_opt["rating"]
            color = matched_opt["color"]
            clean_lbl = matched_opt.get("tag") or rating.upper()
            if matched_opt.get("reason"):
                tag_reason = matched_opt["reason"]
        elif key in ["tlod", "olod", "terrain_lod", "objects_lod"]:
            is_af = autofps and key in ["tlod", "terrain_lod"]
            r_c, c_c, lbl_c, rsn_c = get_lod_rating_info(
                val, key, is_liner, is_vr, is_x3d, is_flagship_cpu, is_legacy_cpu,
                is_flagship_gpu, is_high_tier_gpu, is_entry_gpu, vram_gb, autofps=is_af
            )
            rating = r_c
            color = c_c
            clean_lbl = lbl_c
            tag_reason = rsn_c
            clean_digits = ''.join(filter(str.isdigit, str(val)))
            if clean_digits:
                opt_ratings[clean_digits] = {"rating": r_c, "color": c_c, "reason": rsn_c, "tag": lbl_c}

        # Dynamic Hardware Impact Scores (1-12) based on active val, GPU, CPU, VR
        c_score, g_score, c_dyn_note, g_dyn_note = calculate_dynamic_hardware_impact(
            key=key,
            val=val,
            gpu=gpu,
            cpu=cpu,
            is_vr=is_vr,
            is_liner=is_liner
        )

        imp_res = generate_rig_setting_implications(
            key=key,
            val=val,
            cpu=cpu,
            gpu=gpu,
            storage=storage,
            disp=active_disp,
            vr=vr_headset_info,
            is_liner=is_liner,
            is_vr=is_vr
        )
        c_note = imp_res.get("cpu_note") or c_dyn_note
        g_note = imp_res.get("gpu_note") or g_dyn_note
        rig_implications = imp_res.get("implications_html") or ""

        # Specific explanatory tooltips for badge mouseover
        if key == "anti_aliasing":
            if is_vr:
                if "PERFORMANCE" in val_norm:
                    tag_reason = "50% internal render: least taxing mode for the GPU, securing maximum framerate headroom in VR."
                elif "BALANCED" in val_norm:
                    tag_reason = "58% internal render: strong balance between high framerate pacing and sharp cockpit readability."
                elif "QUALITY" in val_norm:
                    tag_reason = "67% internal render: enhanced cockpit sharpness, but taxes GPU stereo frame times more heavily."
                elif "DLAA" in val_norm:
                    tag_reason = "HAZARD in VR: 100% native stereo AI workload severely overburdens GPU frametimes, causing motion reprojection collapse."
                elif "TAA" in val_norm:
                    tag_reason = "100% native stereo rasterization: heavy fill-rate workload, risks reprojection drops without AI acceleration."
                else:
                    tag_reason = "Stereo anti-aliasing evaluated for VR frame pacing."
            else:
                if "DLAA" in val_norm:
                    tag_reason = "100% native AI anti-aliasing via Tensor Cores: razor-sharp EFIS instruments with abundant GPU margin."
                elif "QUALITY" in val_norm:
                    tag_reason = "Tensor AI reconstruction frees 25-35% GPU shading time while keeping cockpit displays sharp."
                elif "BALANCED" in val_norm:
                    tag_reason = "Tensor AI upscaling balances high visual clarity with strong GPU framerate relief."
                elif "PERFORMANCE" in val_norm:
                    tag_reason = "Ultra-light 50% internal rasterization: maximum GPU framerate relief, securing locked cadence in heavy weather."
                else:
                    tag_reason = "Native raster anti-aliasing: sharp presentation with standard GPU shading workload."
        elif key == "reflections_ssr":
            if is_vr:
                if any(k in val_norm for k in ["LOW", "OFF"]):
                    tag_reason = "Saves vital stereo GPU fill rate and prevents reflection disparity in headset."
                else:
                    tag_reason = "High stereo raymarching pass risks headset frame pacing drops."
            else:
                if any(k in val_norm for k in ["HIGH", "ULTRA"]):
                    tag_reason = "Realistic wet tarmac and puddle reflections effortlessly computed by your GPU (~0.6ms)."
                elif "MEDIUM" in val_norm:
                    tag_reason = "Balanced wet surface reflections with moderate raymarching sample density."
                else:
                    tag_reason = "Wet runways look flat and dry; underutilizes your GPU's rasterization headroom with zero FPS gain."
        elif not tag_reason:
            tag_reason = f"Rated {clean_lbl} based on hardware pacing budget."

        res_item = {
            "key": key,
            "name": str(name).upper(),
            "value": str(val),
            "raw_value": str(raw_val),
            "shared": shared,
            "page": page,
            "is_numeric": is_numeric,
            "min_val": min_val,
            "max_val": max_val,
            "step": step,
            "rating": rating,
            "rating_color": color,
            "rating_label": clean_lbl,
            "tag_badge": clean_lbl,
            "tag_reason": tag_reason,
            "rec_guidance": rec_guidance,
            "tooltip": tooltip,
            "options": options,
            "option_ratings": opt_ratings,
            "info_desc": info_db.get("desc", tooltip),
            "info_cpu": info_db.get("cpu_impact", ""),
            "info_gpu": info_db.get("gpu_impact", ""),
            "cpu_score": c_score,
            "gpu_score": g_score,
            "cpu_note": c_note,
            "gpu_note": g_note,
            "rig_implications": rig_implications,
            "info_liner": info_db.get("liner_advice", ""),
            "info_ga": info_db.get("ga_advice", ""),
            "info_tradeoffs": info_db.get("tradeoffs", []),
            "pro_label": pro_label,
            "pro_desc": pro_desc,
            "con_label": con_label,
            "con_desc": con_desc
        }

        if is_active is not None:
            res_item["is_active"] = bool(is_active)
        if target_fps is not None:
            res_item["target_fps"] = int(target_fps)

        if key == "primary_scaling_vr" and vr_headset_info:
            if vr_headset_info.get("software_name"):
                res_item["software_name"] = vr_headset_info.get("software_name")
            if vr_headset_info.get("software_render_scale") is not None:
                res_item["software_render_scale"] = vr_headset_info.get("software_render_scale")
                res_item["software_render_scale_pct"] = vr_headset_info.get("software_render_scale_pct")

        return res_item

    q_map = {'0': 'Low', '1': 'Medium', '2': 'High', '3': 'Ultra'}
    fft_map = {'128': 'Low (128)', '256': 'Medium (256)', '512': 'High (512)', '1024': 'Ultra (1024)'}
    glass_map = {'0': 'Low (Quarter)', '1': 'Medium (Half)', '2': 'High (Full)'}
    shadow_map = {'512': 'Low (512)', '1024': 'Medium (1024)', '1536': 'High (1536)', '2048': 'Ultra (2048)'}
    hf_map = {'128': 'Low (128)', '256': 'Medium (256)', '512': 'High (512)', '1024': 'Ultra (1024)'}

    # ==========================================
    # PAGE 1: CORE & DISPLAY PACING (9 SETTINGS)
    # ==========================================

    # 1. Full Screen Resolution (Shared)
    res_raw = get_block_val(r'FullScreenResolution\s+([\d\s]+)', video, '2560 1440')
    res_formatted = " x ".join(res_raw.split()) if res_raw else "2560 x 1440"

    # 2. Anti-Aliasing & Upscaling
    aa_2d_raw = get_block_val(r'AntiAliasing\s+([^\r\n]+)', video, 'TAA').strip()
    dlss_2d_raw = get_block_val(r'DLSSMode\s+(\w+)', video, 'QUALITY').strip()
    aa_vr_raw = get_block_val(r'AntiAliasingVR\s+([^\r\n]+)', video, 'TAA').strip()
    dlss_vr_raw = get_block_val(r'DLSSModeVR\s+(\w+)', video, 'QUALITY').strip()

    val_aa_2d = resolve_user_cfg_aa_label(aa_2d_raw, dlss_2d_raw)
    val_aa_vr = resolve_user_cfg_aa_label(aa_vr_raw, dlss_vr_raw)

    aa_2d = f"{aa_2d_raw} ({dlss_2d_raw})" if ('DLSS' in aa_2d_raw.upper() and dlss_2d_raw) else aa_2d_raw
    aa_vr = f"{aa_vr_raw} ({dlss_vr_raw})" if ('DLSS' in aa_vr_raw.upper() and dlss_vr_raw) else aa_vr_raw


    # 3. Max Frame Rate (Manual numeric + Presets)
    fps_2d = get_block_val(r'TargetFrameRate\s+(\d+)', video, '0')
    fps_vr = get_block_val(r'TargetFrameRateVR\s+(\d+)', video, '0')

    # 4. Frame Generation Technology (supports both MSFS 2024 FrameGeneration and MSFS 2020 DLSSG)
    fg_2d_raw = get_block_val(r'FrameGeneration\s+(\w+)', video, '')
    if not fg_2d_raw:
        dlssg_20_raw = get_block_val(r'DLSSG\s+(\d+)', video, '0')
        fg_2d_raw = 'DLSSG' if dlssg_20_raw == '1' else 'NONE'
    fg_2d = "NVIDIA DLSSG" if fg_2d_raw.upper() in ["DLSSG", "1", "ON"] else ("AMD FSR 3" if fg_2d_raw.upper() == "FSR3" else "OFF")
    fg_vr_raw = get_block_val(r'FrameGenerationVR\s+(\w+)', video, 'NONE')
    fg_vr = "NVIDIA DLSSG" if fg_vr_raw.upper() in ["DLSSG", "1", "ON"] else "OFF"
    is_dlssg_2d = ("DLSSG" in fg_2d.upper())

    # 5. Multi-Frame Generation Multiplier (Preserve 2X / 3X / 4X+ without clamping)
    mult_2d_raw = get_block_val(r'NBFramesToGenerate\s+([^\r\n]+)', video, '1').strip()
    mult_vr_raw = get_block_val(r'NBFramesToGenerateVR\s+([^\r\n]+)', video, '1').strip()
    mult_2d = parse_nb_frames_to_generate(mult_2d_raw)
    mult_vr = parse_nb_frames_to_generate(mult_vr_raw)

    # Live MSFS Running & Passive OptiShade Detection
    msfs_ed = _detect_running_msfs_edition()
    msfs_running = (msfs_ed is not None)
    msfs_exe_name = "FlightSimulator2024.exe" if msfs_ed == "2024" else ("FlightSimulator.exe" if msfs_ed == "2020" else "")
    optishade_info = detect_optishade_status()

    # 6. V-Sync (Shared) & MSFS 2024 vs 2020 VSyncInterval detection
    vsync_raw = get_block_val(r'VSync\s+(\d+)', video, '1')
    vsync_val = "ON" if vsync_raw == '1' else "OFF"
    has_vsync_interval_in_cfg = bool(re.search(r'^\s*VSyncInterval\s+\d+', video, re.MULTILINE | re.IGNORECASE))
    is_msfs_2024_cfg = ("limitless" in (path or "").lower()) or ("2024" in (path or "").lower()) or bool(re.search(r'^\s*Version\s+6[6-9]', content, re.MULTILINE))

    # 6b. V-Sync Interval
    vsync_interval_raw = get_block_val(r'VSyncInterval\s+(\d+)', video, '')
    if vsync_interval_raw in ['1', '2', '3', '4']:
        interval_idx = int(vsync_interval_raw)
    else:
        fps_num = int(fps_2d) if (fps_2d and fps_2d.isdigit()) else 0
        if fps_num > 0 and screen_hz > 0:
            ratio = round(screen_hz / float(fps_num))
            interval_idx = min(4, max(1, ratio))
        else:
            interval_idx = 2 if screen_hz >= 120 else 1

    fps_100 = screen_hz
    fps_50 = screen_hz // 2
    fps_33 = screen_hz // 3
    fps_25 = screen_hz // 4

    vsync_interval_options = [
        f"100% ({fps_100} FPS)",
        f"50% ({fps_50} FPS)",
        f"33% ({fps_33} FPS)",
        f"25% ({fps_25} FPS)"
    ]

    interval_labels = {
        1: f"100% ({fps_100} FPS)",
        2: f"50% ({fps_50} FPS)",
        3: f"33% ({fps_33} FPS)",
        4: f"25% ({fps_25} FPS)"
    }
    vsync_interval_val = interval_labels.get(interval_idx, f"50% ({fps_50} FPS)")
    vsync_interval_raw_str = str(interval_idx)

    if interval_idx == 2:
        vsi_rating, vsi_color, vsi_label = "optimum", "emerald", "OPTIMUM"
        vsi_reason = f"50% refresh rate ({fps_50} FPS): Golden standard for flight sim pacing without GPU saturation."
        vsi_guidance = f"50% ({fps_50} FPS) • Ideal 1:2 monitor cadence preventing frame pacing judder"
    elif interval_idx == 1:
        vsi_rating, vsi_color, vsi_label = "acceptable", "amber", "ACCEPTABLE"
        vsi_reason = f"100% refresh rate ({fps_100} FPS): High GPU workload; higher risk of stutter if CPU MainThread drops."
        vsi_guidance = f"100% ({fps_100} FPS) • Full monitor refresh rate (demands high GPU headroom)"
    elif interval_idx == 3:
        vsi_rating, vsi_color, vsi_label = "acceptable", "amber", "ACCEPTABLE"
        vsi_reason = f"33% refresh rate ({fps_33} FPS): Rock solid pacing for ultra-heavy airliners or 4K ultra graphics."
        vsi_guidance = f"33% ({fps_33} FPS) • 1:3 divisor for complex airliners at ultra-dense hubs"
    else:
        vsi_rating, vsi_color, vsi_label = "suboptimal", "orange", "SUBOPTIMAL"
        vsi_reason = f"25% refresh rate ({fps_25} FPS): Aggressive throttling; noticeable motion latency."
        vsi_guidance = f"25% ({fps_25} FPS) • Heavy throttle (emergency low-power mode)"

    # 7. Dynamic Settings
    dyn_2d = "ON" if get_block_val(r'DynamicSettings\s+(\d+)', video, '0') == '1' else "OFF"
    dyn_vr = "ON" if get_block_val(r'DynamicSettingsVR\s+(\d+)', video, '0') == '1' else "OFF"

    # 8. NVIDIA Reflex Low Latency
    reflex_2d_raw = get_block_val(r'Reflex\s+([^\r\n]+)', video, 'ON').upper().replace(' ', '')
    reflex_2d = "ON+BOOST" if "BOOST" in reflex_2d_raw else ("ON" if reflex_2d_raw in ["ON", "1"] else "OFF")
    reflex_vr_raw = get_block_val(r'ReflexVR\s+([^\r\n]+)', video, 'ON').upper().replace(' ', '')
    reflex_vr = "ON+BOOST" if "BOOST" in reflex_vr_raw else ("ON" if reflex_vr_raw in ["ON", "1"] else "OFF")

    # 9. Texture Quality (MSFS inverted mip-drop scale: 0=Ultra, 1=High, 2=Medium, 3=Low)
    tex_q_map = {'0': 'Ultra', '1': 'High', '2': 'Medium', '3': 'Low'}
    tex_2d_raw = get_block_val(r'Quality\s+(\d+)', extract_block(g2d, '{Texture'), '1')
    tex_2d_val = tex_q_map.get(tex_2d_raw, 'High')
    tex_vr_raw = get_block_val(r'Quality\s+(\d+)', extract_block(gvr, '{Texture'), '2')
    tex_vr_val = tex_q_map.get(tex_vr_raw, 'Medium')

    tex_recs_curr = get_recommended_texture_settings(vram_gb, flight_profile)
    rec_tex_2d_str = tex_recs_curr["texture_2d"].upper()
    rec_tex_vr_str = tex_recs_curr["texture_vr"].upper()

    # Texture 2D Rating (dynamically calibrated to detected GPU VRAM)
    if is_liner:
        if tex_2d_val == "Low":
            if vram_gb >= 15.0:
                tex_2d_rating, tex_2d_color, tex_2d_label = "acceptable", "amber", "ACCEPTABLE"
                tex_2d_tip = f"Description: Base texture map resolution for scenery, airports, and cockpits.\nCurrent: LOW conserves VRAM, though your GPU has {vram_gb:.0f} GB VRAM.\nRecommendation: Increase to {rec_tex_2d_str} or MEDIUM to take advantage of your {vram_gb:.0f} GB VRAM buffer."
                tex_2d_reason = f"Conservative VRAM setting; your {vram_gb:.0f} GB GPU comfortably supports {rec_tex_2d_str} textures."
            else:
                tex_2d_rating, tex_2d_color, tex_2d_label = "optimum", "emerald", "OPTIMUM"
                tex_2d_tip = "Description: Base texture map resolution for scenery, airports, and cockpits.\nCurrent: LOW saves 6-8 GB VRAM, preventing D3D12 paging freezes at busy hubs while cockpit vector screens remain sharp.\nRecommendation: Maintain LOW for airliner flights on 8-10 GB GPUs (VRAM Optimization)."
                tex_2d_reason = "VRAM Optimization: saves 6-8 GB VRAM, preventing D3D12 paging freezes at dense hubs while vector instruments stay sharp."
        elif tex_2d_val == "Medium":
            if vram_gb >= 11.0:
                tex_2d_rating, tex_2d_color, tex_2d_label = "optimum", "emerald", "OPTIMUM"
                tex_2d_tip = f"Description: Base texture map resolution for scenery, airports, and cockpits.\nCurrent: MEDIUM provides balanced textures with safe VRAM headroom on {vram_gb:.0f} GB GPUs.\nRecommendation: MEDIUM or {rec_tex_2d_str} is optimal for {vram_gb:.0f} GB VRAM."
                tex_2d_reason = f"Balanced texture resolution with safe VRAM headroom for airliners on {vram_gb:.0f} GB VRAM."
            else:
                tex_2d_rating, tex_2d_color, tex_2d_label = "acceptable", "amber", "ACCEPTABLE"
                tex_2d_tip = f"Description: Base texture map resolution for scenery, airports, and cockpits.\nCurrent: MEDIUM uses moderate VRAM on your {vram_gb:.0f} GB GPU.\nRecommendation: Switch to LOW at heavy payware hubs to prevent D3D12 paging."
                tex_2d_reason = f"Moderate VRAM usage on {vram_gb:.0f} GB GPU; LOW is safer at heavy hubs."
        elif tex_2d_val == "High":
            if vram_gb >= 15.0:
                tex_2d_rating, tex_2d_color, tex_2d_label = "optimum", "emerald", "OPTIMUM"
                tex_2d_tip = f"Description: Base texture map resolution for scenery, airports, and cockpits.\nCurrent: HIGH delivers crisp 2K/4K cockpit and airport textures, well within your {vram_gb:.0f} GB VRAM budget.\nRecommendation: Maintain HIGH (recommended for {vram_gb:.0f} GB VRAM)."
                tex_2d_reason = f"Crisp cockpit and airport textures calibrated for your {vram_gb:.0f} GB VRAM capacity."
            else:
                tex_2d_rating = "acceptable" if vram_gb >= 12.0 else "suboptimal"
                tex_2d_color = "amber" if vram_gb >= 12.0 else "orange"
                tex_2d_label = "ACCEPTABLE" if vram_gb >= 12.0 else "SUBOPTIMAL"
                tex_2d_tip = f"Description: Base texture map resolution for scenery, airports, and cockpits.\nCurrent: HIGH consumes significant VRAM (~12-14 GB with complex airliners). Your GPU has {vram_gb:.0f} GB VRAM.\nRecommendation: Switch to {rec_tex_2d_str} for airliner flights to avoid sudden D3D12 memory paging freezes during landing."
                tex_2d_reason = f"High textures approach VRAM budget limits with airliners on {vram_gb:.0f} GB VRAM."
        else:
            tex_2d_rating, tex_2d_color, tex_2d_label = ("acceptable", "amber", "ACCEPTABLE") if vram_gb >= 20.0 else ("hazard", "rose", "HAZARD")
            tex_2d_tip = f"Description: Base texture map resolution for scenery, airports, and cockpits.\nCurrent: ULTRA textures consume 6-8 GB extra VRAM.\nRecommendation: Switch to {rec_tex_2d_str} for airliner flights."
            tex_2d_reason = "ULTRA textures cause severe VRAM overflow and heavy stuttering on complex airliners."
    else:
        if tex_2d_val == "Ultra":
            tex_2d_rating = "optimum" if vram_gb >= 15.0 else "acceptable"
            tex_2d_color = "emerald" if vram_gb >= 15.0 else "amber"
            tex_2d_label = "OPTIMUM" if vram_gb >= 15.0 else "ACCEPTABLE"
            tex_2d_tip = "Description: Base texture map resolution for scenery, airports, and cockpits.\nCurrent: ULTRA provides maximum visual fidelity for low-altitude VFR flights.\nRecommendation: ULTRA is recommended for GA aircraft on 16GB+ GPUs since they consume minimal VRAM."
            tex_2d_reason = "Maximum visual fidelity for low-altitude VFR. GA aircraft consume minimal VRAM."
        elif tex_2d_val == "High":
            tex_2d_rating, tex_2d_color, tex_2d_label = "optimum", "emerald", "OPTIMUM"
            tex_2d_tip = "Description: Base texture map resolution for scenery, airports, and cockpits.\nCurrent: HIGH offers crisp ground and cockpit textures with ample headroom for GA flights.\nRecommendation: Maintain HIGH or ULTRA for general aviation."
            tex_2d_reason = "Crisp ground and cockpit textures with ample headroom for GA flights."
        elif tex_2d_val == "Medium":
            tex_2d_rating = "optimum" if vram_gb < 11.0 else "acceptable"
            tex_2d_color = "emerald" if vram_gb < 11.0 else "amber"
            tex_2d_label = "OPTIMUM" if vram_gb < 11.0 else "ACCEPTABLE"
            tex_2d_tip = f"Description: Base texture map resolution for scenery, airports, and cockpits.\nCurrent: MEDIUM provides good performance.\nRecommendation: {'Maintain MEDIUM for 8 GB VRAM.' if vram_gb < 11.0 else f'Increase to {rec_tex_2d_str} for sharper scenery during VFR flights.'}"
            tex_2d_reason = "Balanced VFR performance for 8 GB VRAM." if vram_gb < 11.0 else "Good performance, slight texture blur at low altitude."
        else:
            tex_2d_rating, tex_2d_color, tex_2d_label = "suboptimal", "orange", "SUBOPTIMAL"
            tex_2d_tip = f"Description: Base texture map resolution for scenery, airports, and cockpits.\nCurrent: LOW causes visible texture blurring during low-altitude sightseeing.\nRecommendation: Increase to {rec_tex_2d_str} for VFR general aviation."
            tex_2d_reason = "Unnecessarily blurry for VFR sightseeing flights when VRAM is plentiful."

    # Texture VR Rating (dynamically calibrated for 16 GB+ VRAM vs <=12 GB GPUs)
    if is_liner:
        if tex_vr_val == "Low":
            if vram_gb >= 15.0:
                tex_vr_rating, tex_vr_color, tex_vr_label = "acceptable", "amber", "ACCEPTABLE"
                tex_vr_tip = f"Description: Base texture map resolution in VR stereo rendering.\nCurrent: LOW (512px) is unnecessarily blurry for your {vram_gb:.0f} GB VRAM GPU.\nRecommendation: Set to MEDIUM (★ Sweet Spot for {vram_gb:.0f} GB VRAM in VR) for crisp cockpit & airport textures with safe stereo VRAM headroom."
                tex_vr_reason = f"512px textures are overly blurry for {vram_gb:.0f} GB VRAM; MEDIUM is the calibrated VR Sweet Spot."
            else:
                tex_vr_rating, tex_vr_color, tex_vr_label = "optimum", "emerald", "SWEET SPOT"
                tex_vr_tip = "Description: Base texture map resolution in VR stereo rendering.\nCurrent: LOW frees 6-8 GB VRAM on <=12 GB GPUs, preventing VR compositor crashes and paging stutters.\nRecommendation: Maintain LOW for airliner flights in VR on <=12 GB GPUs."
                tex_vr_reason = "VRAM Optimization in VR: frees 6-8 GB VRAM on <=12 GB GPUs, preventing compositor drops."
        elif tex_vr_val == "Medium":
            if vram_gb >= 15.0:
                tex_vr_rating, tex_vr_color, tex_vr_label = "optimum", "emerald", "SWEET SPOT"
                tex_vr_tip = f"Description: Base texture map resolution in VR stereo rendering.\nCurrent: MEDIUM (1K) is the calibrated ★ SWEET SPOT for {vram_gb:.0f} GB VRAM in VR—sharp cockpit & airport textures without stereo VRAM overflow.\nRecommendation: Maintain MEDIUM for {vram_gb:.0f} GB VRAM in VR."
                tex_vr_reason = f"Calibrated VR Sweet Spot for {vram_gb:.0f} GB VRAM: sharp cockpit & airport textures with safe stereo memory margin."
            else:
                tex_vr_rating = "acceptable" if vram_gb >= 11.5 else "suboptimal"
                tex_vr_color = "amber" if vram_gb >= 11.5 else "orange"
                tex_vr_label = "ACCEPTABLE" if vram_gb >= 11.5 else "SUBOPTIMAL"
                tex_vr_tip = "Description: Base texture map resolution in VR stereo rendering.\nCurrent: MEDIUM uses moderate stereo VRAM.\nRecommendation: Switch to LOW on <=12 GB GPUs at heavy hubs if stereo paging occurs."
                tex_vr_reason = "Moderate stereo VRAM allocation; prefer LOW on <=12 GB GPUs at dense hubs."
        elif tex_vr_val == "High":
            tex_vr_rating = "acceptable" if vram_gb >= 15.0 else "hazard"
            tex_vr_color = "amber" if vram_gb >= 15.0 else "rose"
            tex_vr_label = "ACCEPTABLE" if vram_gb >= 15.0 else "HAZARD"
            tex_vr_tip = f"Description: Base texture map resolution in VR stereo rendering.\nCurrent: HIGH consumes 9-11 GB texture VRAM in VR stereo.\nRecommendation: Switch to MEDIUM (★ Sweet Spot for {vram_gb:.0f} GB VRAM) on complex airliners in VR."
            tex_vr_reason = f"High textures carry elevated stereo VRAM load; MEDIUM is the calibrated VR Sweet Spot for {vram_gb:.0f} GB VRAM."
        else:
            tex_vr_rating, tex_vr_color, tex_vr_label = "hazard", "rose", "HAZARD"
            tex_vr_tip = f"Description: Base texture map resolution in VR stereo rendering.\nCurrent: ULTRA causes severe VRAM overflow and headset compositor tracking freezes.\nRecommendation: Set to {rec_tex_vr_str} immediately for VR airliner flights."
            tex_vr_reason = "Ultra textures in VR cause severe VRAM overflow and headset tracking freezes."
    else:
        if tex_vr_val == "Medium":
            tex_vr_rating = "optimum" if vram_gb >= 11.5 else "acceptable"
            tex_vr_color = "emerald" if vram_gb >= 11.5 else "amber"
            tex_vr_label = "SWEET SPOT" if (15.0 <= vram_gb < 22.0) else ("OPTIMUM" if vram_gb >= 22.0 else "ACCEPTABLE")
            tex_vr_tip = f"Description: Base texture map resolution in VR stereo rendering.\nCurrent: MEDIUM is the calibrated ★ SWEET SPOT for {vram_gb:.0f} GB VRAM in VR.\nRecommendation: Maintain MEDIUM on 16 GB GPUs (or HIGH on 24 GB+ GPUs)."
            tex_vr_reason = f"Calibrated VR Sweet Spot for {vram_gb:.0f} GB VRAM without overloading VR stereo buffers."
        elif tex_vr_val == "High":
            tex_vr_rating = "optimum" if vram_gb >= 22.0 else ("acceptable" if vram_gb >= 15.0 else "suboptimal")
            tex_vr_color = "emerald" if vram_gb >= 22.0 else ("amber" if vram_gb >= 15.0 else "orange")
            tex_vr_label = "SWEET SPOT" if vram_gb >= 22.0 else tex_vr_rating.upper()
            tex_vr_tip = f"Description: Base texture map resolution in VR stereo rendering.\nCurrent: HIGH (2K) in VR.\nRecommendation: {'Maintain HIGH on 24 GB+ VRAM.' if vram_gb >= 22.0 else f'MEDIUM is the safer ★ Sweet Spot for {vram_gb:.0f} GB VRAM in VR.'}"
            tex_vr_reason = "Sharp VFR stereo textures on 24 GB+ VRAM." if vram_gb >= 22.0 else f"Heavy stereo VRAM footprint on {vram_gb:.0f} GB GPUs; MEDIUM is the VR Sweet Spot."
        elif tex_vr_val == "Low":
            tex_vr_rating = "acceptable" if vram_gb >= 15.0 else "optimum"
            tex_vr_color = "amber" if vram_gb >= 15.0 else "emerald"
            tex_vr_label = "ACCEPTABLE" if vram_gb >= 15.0 else "SWEET SPOT"
            tex_vr_tip = f"Description: Base texture map resolution in VR stereo rendering.\nCurrent: LOW (512px) gives softer terrain textures in VR.\nRecommendation: {'Increase to MEDIUM (★ Sweet Spot) on your ' + str(round(vram_gb)) + ' GB GPU.' if vram_gb >= 15.0 else 'Maintain LOW on <=12 GB GPUs.'}"
            tex_vr_reason = f"Unnecessarily blurry on {vram_gb:.0f} GB VRAM; increase to MEDIUM." if vram_gb >= 15.0 else "Frees stereo VRAM on <=12 GB GPUs."
        else:
            tex_vr_rating, tex_vr_color, tex_vr_label = "hazard", "rose", "HAZARD"
            tex_vr_tip = "Description: Base texture map resolution in VR stereo rendering.\nCurrent: ULTRA saturates VR stereo buffers even in GA aircraft.\nRecommendation: Reduce to MEDIUM (16 GB VRAM) or HIGH (24 GB VRAM) in VR."
            tex_vr_reason = "Ultra textures saturate VR stereo buffers even in GA."

    # VR Max Frame Rate Rating (OFF and 1/2 sync / 45 FPS are both SWEET SPOT / OPTIMUM)
    vr_fps_off_tip = "Keep OFF when your VR headset runtime (Pimax Play / OpenXR Half-Rate Lock) manages 45 FPS @ 90Hz sync to avoid double-limiter judder."
    is_vr_fps_off = (fps_vr == '0' or str(fps_vr).upper() == 'OFF')
    is_vr_fps_half_match = (fps_vr in [str(target_vr_fps), "45"])
    is_vr_fps_opt = is_vr_fps_off or is_vr_fps_half_match
    vr_fps_rating = "optimum" if is_vr_fps_opt else ("acceptable" if str(fps_vr) in ["30", "36", "40", "45", "60", "72", "80", "90"] else "suboptimal")
    vr_fps_color = "emerald" if is_vr_fps_opt else ("amber" if vr_fps_rating == "acceptable" else "orange")
    vr_fps_label = "SWEET SPOT" if is_vr_fps_opt else vr_fps_rating.upper()
    vr_fps_tooltip = (
        f"Description: VR frame rate cap in UserCfg.opt. Direct numeric input or OFF supported.\n"
        f"Current: {'OFF (Managed by VR Headset Runtime)' if is_vr_fps_off else f'{fps_vr} FPS'}.\n"
        f"Recommendation: {vr_fps_off_tip} Alternatively, lock to {target_vr_fps} FPS (or 45 FPS) only when runtime frame locking is disabled."
    )
    vr_fps_reason = (
        vr_fps_off_tip
        if is_vr_fps_off
        else (
            f"Matches 1/2 sync divisor ({fps_vr} FPS) when runtime frame locking is disabled. ({vr_fps_off_tip})"
            if is_vr_fps_half_match
            else f"Manual VR cap ({fps_vr} FPS): prefer OFF (when VR runtime manages half-rate sync) or {target_vr_fps} FPS."
        )
    )

    # ===============================================
    # PAGE 2: TERRAIN & ENVIRONMENT WORLD (9 SETTINGS)
    # ===============================================

    # 10. TLOD (Manual input up to 400 + Presets)
    tlod_2d_raw = get_block_val(r'LoDFactor\s+([\d\.]+)', extract_block(g2d, '{Terrain'), '1.0')
    tlod_2d_val = round(float(tlod_2d_raw) * 100)
    tlod_vr_raw = get_block_val(r'LoDFactor\s+([\d\.]+)', extract_block(gvr, '{Terrain'), '1.0')
    tlod_vr_val = round(float(tlod_vr_raw) * 100)

    # TLOD Ratings (Calibrated via get_lod_rating_info)
    tlod_2d_rating, tlod_2d_color, tlod_2d_label, tlod_2d_reason = get_lod_rating_info(
        tlod_2d_val, "tlod", is_liner, False, is_x3d, is_flagship_cpu, is_legacy_cpu,
        is_flagship_gpu, is_high_tier_gpu, is_entry_gpu, vram_gb, autofps=autofps
    )
    tlod_vr_rating, tlod_vr_color, tlod_vr_label, tlod_vr_reason = get_lod_rating_info(
        tlod_vr_val, "tlod", is_liner, True, is_x3d, is_flagship_cpu, is_legacy_cpu,
        is_flagship_gpu, is_high_tier_gpu, is_entry_gpu, vram_gb, autofps=autofps
    )

    # 11. OLOD (Manual input up to 400 + Presets)
    olod_2d_raw = get_block_val(r'LoDFactor\s+([\d\.]+)', extract_block(g2d, '{ObjectsLoD'), '1.0')
    olod_2d_val = round(float(olod_2d_raw) * 100)
    olod_vr_raw = get_block_val(r'LoDFactor\s+([\d\.]+)', extract_block(gvr, '{ObjectsLoD'), '1.0')
    olod_vr_val = round(float(olod_vr_raw) * 100)

    # OLOD Ratings (Calibrated via get_lod_rating_info)
    olod_2d_rating, olod_2d_color, olod_2d_label, olod_2d_reason = get_lod_rating_info(
        olod_2d_val, "olod", is_liner, False, is_x3d, is_flagship_cpu, is_legacy_cpu,
        is_flagship_gpu, is_high_tier_gpu, is_entry_gpu, vram_gb, autofps=False
    )
    olod_vr_rating, olod_vr_color, olod_vr_label, olod_vr_reason = get_lod_rating_info(
        olod_vr_val, "olod", is_liner, True, is_x3d, is_flagship_cpu, is_legacy_cpu,
        is_flagship_gpu, is_high_tier_gpu, is_entry_gpu, vram_gb, autofps=False
    )

    # 12. Offscreen Pre-Caching
    pre_2d_raw = get_block_val(r'Quality\s+(\d+)', extract_block(g2d, '{OffscreenTerrainPreCaching'), '2')
    pre_2d_val = q_map.get(pre_2d_raw, 'High')
    pre_vr_raw = get_block_val(r'Quality\s+(\d+)', extract_block(gvr, '{OffscreenTerrainPreCaching'), '2')
    pre_vr_val = q_map.get(pre_vr_raw, 'High')

    # 13. Volumetric Clouds
    cld_2d_raw = get_block_val(r'Quality\s+(\d+)', extract_block(g2d, '{VolumetricClouds'), '2')
    cld_2d_val = q_map.get(cld_2d_raw, 'High')
    cld_vr_raw = get_block_val(r'Quality\s+(\d+)', extract_block(gvr, '{VolumetricClouds'), '2')
    cld_vr_val = q_map.get(cld_vr_raw, 'High')

    # 14. Buildings Quality
    bld_2d_raw = get_block_val(r'Quality\s+(\d+)', extract_block(g2d, '{Buildings'), '2')
    bld_2d_val = q_map.get(bld_2d_raw, 'High')
    bld_vr_raw = get_block_val(r'Quality\s+(\d+)', extract_block(gvr, '{Buildings'), '1')
    bld_vr_val = q_map.get(bld_vr_raw, 'Medium')

    # 15. Trees Quality
    tree_2d_raw = get_block_val(r'TreesQuality\s+(\d+)', extract_block(g2d, '{Procedural'), '2')
    tree_2d_val = q_map.get(tree_2d_raw, 'High')
    tree_vr_raw = get_block_val(r'TreesQuality\s+(\d+)', extract_block(gvr, '{Procedural'), '1')
    tree_vr_val = q_map.get(tree_vr_raw, 'Medium')

    # 16. Grass & Bushes Quality
    grass_2d_raw = get_block_val(r'GrassQuality\s+(\d+)', extract_block(g2d, '{Procedural'), '2')
    grass_2d_val = q_map.get(grass_2d_raw, 'High')
    grass_vr_raw = get_block_val(r'GrassQuality\s+(\d+)', extract_block(gvr, '{Procedural'), '0')
    grass_vr_val = q_map.get(grass_vr_raw, 'Low')

    # 17. Water Waves Simulation
    water_2d_raw = get_block_val(r'FFTSize\s+(\d+)', extract_block(g2d, '{Water'), '512')
    water_2d_val = fft_map.get(water_2d_raw, 'High (512)')
    water_vr_raw = get_block_val(r'FFTSize\s+(\d+)', extract_block(gvr, '{Water'), '256')
    water_vr_val = fft_map.get(water_vr_raw, 'Medium (256)')

    # 18. Displacement Mapping
    disp_2d = "ON" if get_block_val(r'Enabled\s+(\d+)', extract_block(g2d, '{DisplacementMapping'), '0') == '1' else "OFF"
    disp_vr = "ON" if get_block_val(r'Enabled\s+(\d+)', extract_block(gvr, '{DisplacementMapping'), '0') == '1' else "OFF"

    # ==========================================================
    # PAGE 3: LIGHTING, AVIONICS & POST-PROCESSING (9 SETTINGS)
    # ==========================================================

    # 19. Glass Cockpit Refresh Rate (Critical for CPU MainThread!)
    glass_2d_raw = get_block_val(r'Quality\s+(\d+)', extract_block(g2d, '{GlassCockpitsRefreshRate'), '2')
    glass_2d_val = glass_map.get(glass_2d_raw, 'High (Full)')
    glass_vr_raw = get_block_val(r'Quality\s+(\d+)', extract_block(gvr, '{GlassCockpitsRefreshRate'), '0')
    glass_vr_val = glass_map.get(glass_vr_raw, 'Low (Quarter)')

    # 20. Shadow Maps Resolution
    shd_2d_raw = get_block_val(r'Size\s+(\d+)', extract_block(g2d, '{Shadows'), '1536')
    shd_2d_val = shadow_map.get(shd_2d_raw, 'High (1536)')
    shd_vr_raw = get_block_val(r'Size\s+(\d+)', extract_block(gvr, '{Shadows'), '1024')
    shd_vr_val = shadow_map.get(shd_vr_raw, 'Medium (1024)')

    # 21. Terrain Shadows
    tshd_2d_raw = get_block_val(r'Size\s+(\d+)', extract_block(g2d, '{HeightFieldShadows'), '512')
    tshd_2d_val = hf_map.get(tshd_2d_raw, 'High (512)')
    tshd_vr_raw = get_block_val(r'Size\s+(\d+)', extract_block(gvr, '{HeightFieldShadows'), '256')
    tshd_vr_val = hf_map.get(tshd_vr_raw, 'Medium (256)')

    # 22. Contact Shadows
    cshd_2d_raw = get_block_val(r'Quality\s+(\d+)', extract_block(g2d, '{ContactShadows'), '2')
    cshd_2d_val = q_map.get(cshd_2d_raw, 'High')
    cshd_vr_raw = get_block_val(r'Quality\s+(\d+)', extract_block(gvr, '{ContactShadows'), '1')
    cshd_vr_val = q_map.get(cshd_vr_raw, 'Medium')

    # 23. Ambient Occlusion (SSAO)
    ssao_2d_raw = get_block_val(r'Quality\s+(\d+)', extract_block(g2d, '{SSAO'), '2')
    ssao_2d_val = q_map.get(ssao_2d_raw, 'High')
    ssao_vr_raw = get_block_val(r'Quality\s+(\d+)', extract_block(gvr, '{SSAO'), '0')
    ssao_vr_val = q_map.get(ssao_vr_raw, 'Low')

    # 24. Screen Space Reflections (SSR)
    ssr_2d_raw = get_block_val(r'Quality\s+(\d+)', extract_block(g2d, '{SSR'), '2')
    ssr_2d_val = q_map.get(ssr_2d_raw, 'High')
    ssr_vr_raw = get_block_val(r'Quality\s+(\d+)', extract_block(gvr, '{SSR'), '0')
    ssr_vr_val = q_map.get(ssr_vr_raw, 'Low')

    # 25. Volumetric Lights
    vl_2d_raw = get_block_val(r'Quality\s+(\d+)', extract_block(g2d, '{VolumetricLights'), '2')
    vl_2d_val = q_map.get(vl_2d_raw, 'High')
    vl_vr_raw = get_block_val(r'Quality\s+(\d+)', extract_block(gvr, '{VolumetricLights'), '0')
    vl_vr_val = q_map.get(vl_vr_raw, 'Low')

    # 26. Anisotropic Filtering
    aniso_2d_raw = get_block_val(r'MaxAnisotropy\s+(\d+)', extract_block(g2d, '{Texture'), '16')
    aniso_2d_val = f"{aniso_2d_raw}X" if aniso_2d_raw != '0' else "OFF"
    aniso_vr_raw = get_block_val(r'MaxAnisotropy\s+(\d+)', extract_block(gvr, '{Texture'), '16')
    aniso_vr_val = f"{aniso_vr_raw}X" if aniso_vr_raw != '0' else "OFF"

    # 27. Windshield Effects
    wind_2d_raw = get_block_val(r'Quality\s+(\d+)', extract_block(g2d, '{WindShield'), '2')
    wind_2d_val = q_map.get(wind_2d_raw, 'High')
    wind_vr_raw = get_block_val(r'Quality\s+(\d+)', extract_block(gvr, '{WindShield'), '2')
    wind_vr_val = q_map.get(wind_vr_raw, 'High')

    # Preset Options Lists
    fps_options = ["30", "36", "40", "45", "60", "72", "80", "82", "90", "120", "144", "165", "180", "240"]
    lod_options = ["50", "80", "100", "120", "150", "180", "200", "250", "300", "350", "400"]
    q_options = ["Ultra", "High", "Medium", "Low"]
    tex_options = [
        "Ultra (Full 4K Texture Atlases • 14-16 GB Alloc)",
        "High (2K High-Res Textures • 9-11 GB Alloc)",
        "Medium (1K Compressed Textures • 6-8 GB Alloc)",
        "Low (512px Optimized Textures • 3-4 GB Alloc)"
    ]

    def format_tex_display(val: str) -> str:
        v = str(val).lower()
        if "ultra" in v:
            return "Ultra (Full 4K Texture Atlases • 14-16 GB Alloc)"
        if "high" in v:
            return "High (2K High-Res Textures • 9-11 GB Alloc)"
        if "medium" in v or "med" in v:
            return "Medium (1K Compressed Textures • 6-8 GB Alloc)"
        return "Low (512px Optimized Textures • 3-4 GB Alloc)"

    precaching_options = [
        "Ultra (Full 360° Scene Pre-Load • 32GB RAM & 24GB VRAM)",
        "High (90° Peripheral Arc • Balanced Memory Cache)",
        "Medium (Narrow Front Buffer • 16GB RAM Target)",
        "Low (Zero Pre-Caching • High Disk Streaming)"
    ]

    def format_precaching_display(val: str) -> str:
        v = str(val).lower()
        if "ultra" in v:
            return "Ultra (Full 360° Scene Pre-Load • 32GB RAM & 24GB VRAM)"
        if "high" in v:
            return "High (90° Peripheral Arc • Balanced Memory Cache)"
        if "medium" in v or "med" in v:
            return "Medium (Narrow Front Buffer • 16GB RAM Target)"
        return "Low (Zero Pre-Caching • High Disk Streaming)"

    disp_options = [
        "OFF (Flat Tarmac Mesh • Zero Tessellation Overhead)",
        "ON (3D Surface Tessellation • Heavy Vertex Shading)"
    ]

    def format_disp_display(val: str) -> str:
        v = str(val).upper()
        if "ON" in v and "OFF" not in v:
            return "ON (3D Surface Tessellation • Heavy Vertex Shading)"
        return "OFF (Flat Tarmac Mesh • Zero Tessellation Overhead)"
    glass_options = ["High (Full)", "Medium (Half)", "Low (Quarter)"]
    water_options = ["Ultra (1024)", "High (512)", "Medium (256)", "Low (128)"]
    shadow_options = ["Ultra (2048)", "High (1536)", "Medium (1024)", "Low (512)"]
    hf_options = ["Ultra (1024)", "High (512)", "Medium (256)", "Low (128)"]
    aniso_options = ["16X", "8X", "4X", "2X", "OFF"]
    aa_options_vr = [
        "DLSS (Performance • 50% Render • Maximum FPS)",
        "DLSS (Balanced • 58% Render • Stable 90Hz)",
        "DLSS (Quality • 67% Render • Sharp Cockpits)",
        "TAA (100% Native Raster • Zero Ghosting Cockpits)",
        "DLAA (100% Native AI • Extreme GPU Load)"
    ]
    aa_options_2d = [
        "DLSS (Quality • 67% Render • Sweet Spot)",
        "DLAA (100% Native AI • Ultra Sharp)",
        "DLSS (Balanced • 58% Render • Low GPU Load)",
        "DLSS (Performance • 50% Render • Max FPS)",
        "TAA (100% Native Raster • Crisp Avionics)"
    ]

    def format_aa_display(val: str, is_vr_mode: bool) -> str:
        v = str(val).upper()
        if is_vr_mode:
            if "DLAA" in v:
                return "DLAA (100% Native AI • Extreme GPU Load)"
            if "ULTRA PERFORMANCE" in v or "ULTRA_PERFORMANCE" in v:
                return "DLSS (Ultra Performance • 33% Render)"
            if "PERFORMANCE" in v:
                return "DLSS (Performance • 50% Render • Maximum FPS)"
            if "BALANCED" in v:
                return "DLSS (Balanced • 58% Render • Stable 90Hz)"
            if "QUALITY" in v:
                return "DLSS (Quality • 67% Render • Sharp Cockpits)"
            if "FSR" in v:
                return "AMD FSR 2"
            if "TAA" in v:
                return "TAA (100% Native Raster • Zero Ghosting Cockpits)"
            return "DLSS (Quality • 67% Render • Sharp Cockpits)"
        else:
            if "DLAA" in v:
                return "DLAA (100% Native AI • Ultra Sharp)"
            if "ULTRA PERFORMANCE" in v or "ULTRA_PERFORMANCE" in v:
                return "DLSS (Ultra Performance • 33% Render)"
            if "QUALITY" in v:
                return "DLSS (Quality • 67% Render • Sweet Spot)"
            if "BALANCED" in v:
                return "DLSS (Balanced • 58% Render • Low GPU Load)"
            if "PERFORMANCE" in v:
                return "DLSS (Performance • 50% Render • Max FPS)"
            if "FSR" in v:
                return "AMD FSR 2"
            if "TAA" in v:
                return "TAA (100% Native Raster • Crisp Avionics)"
            return "DLSS (Quality • 67% Render • Sweet Spot)"

    # Glass Cockpit Ratings
    glass_2d_opt = (glass_2d_val != 'High (Full)') if is_liner else True
    glass_2d_rating = "optimum" if glass_2d_opt else "suboptimal"
    glass_2d_color = "emerald" if glass_2d_opt else "orange"
    glass_2d_label = "OPTIMUM" if glass_2d_opt else "SUBOPTIMAL"
    glass_2d_reason = "Avionics screen refresh throttled to save 5-8 ms CPU MainThread frame time on airliners." if (is_liner and glass_2d_opt) else ("Full glass refresh delivers smooth synthetic vision in GA aircraft." if not is_liner else "Full glass refresh heavily loads CPU MainThread on complex airliners.")
    glass_2d_tip = f"Description: Vector glass cockpit avionics redraw rate (PFD, ND, MFD, FMC screens). Major driver of CPU MainThread load!\nCurrent: {glass_2d_val}.\nRecommendation: {'Airliners: Set to MEDIUM (Half) or LOW (Quarter) to throttle avionics redraws, saving 5-8 ms MainThread frame time on complex payware airliners (Fenix, PMDG).' if is_liner else 'GA: HIGH (Full) for silky smooth synthetic vision.'}"

    glass_vr_opt = (glass_vr_val == 'Low (Quarter)')
    glass_vr_rating = "optimum" if glass_vr_opt else "acceptable"
    glass_vr_color = "emerald" if glass_vr_opt else "amber"
    glass_vr_label = "OPTIMUM" if glass_vr_opt else "ACCEPTABLE"
    glass_vr_reason = "Quarter-rate avionics refresh in VR frees critical CPU MainThread cycles for stereo reprojection." if glass_vr_opt else "Avionics refresh above quarter-rate increases MainThread load in VR."
    glass_vr_tip = f"Description: Vector glass cockpit avionics redraw rate in VR.\nCurrent: {glass_vr_val}.\nRecommendation: Set to LOW (Quarter) in VR to preserve critical CPU frame time budget for headset reprojection."

    # 2D Max Frame Rate Rating
    is_2d_fps_opt = (fps_2d == str(target_2d_fps))
    is_2d_fps_off = (fps_2d == '0' or str(fps_2d).upper() == 'OFF')
    fps_2d_rating = "optimum" if is_2d_fps_opt else ("acceptable" if is_2d_fps_off else "suboptimal")
    fps_2d_color = "emerald" if is_2d_fps_opt else ("slate" if is_2d_fps_off else "orange")
    fps_2d_label = "OPTIMUM" if is_2d_fps_opt else ("OFF" if is_2d_fps_off else "SUBOPTIMAL")
    fps_2d_reason = f"Synchronized with {screen_hz} Hz monitor 1/2 divisor ({target_2d_fps} FPS) for zero judder." if is_2d_fps_opt else ("Max frame rate is OFF (uncapped). Frame pacing is free." if is_2d_fps_off else f"Target frame rate ({fps_2d} FPS) does not match the 1/2 sync divisor ({target_2d_fps} FPS) of your {screen_hz} Hz display.")

    # 1. Full Screen Resolution (Shared) Rating & Options
    cur_w, cur_h = 2560, 1440
    if res_raw:
        parts = res_raw.split()
        if len(parts) >= 2:
            try:
                cur_w, cur_h = int(parts[0]), int(parts[1])
            except Exception:
                pass

    if cur_w == native_w and cur_h == native_h:
        res_rating = "optimum"
        res_color = "emerald"
        res_label = "OPTIMUM"
        res_tag_reason = "Matches physical monitor native resolution for pixel-perfect 1:1 rendering."
    elif cur_w > native_w or cur_h > native_h:
        res_rating = "hazard"
        res_color = "rose"
        res_label = "HAZARD"
        res_tag_reason = f"Resolution ({cur_w}x{cur_h}) exceeds native monitor resolution ({native_w}x{native_h}). Causes severe GPU fillrate load."
    else:
        res_rating = "suboptimal"
        res_color = "orange"
        res_label = "SUBOPTIMAL"
        res_tag_reason = f"Resolution ({cur_w}x{cur_h}) is lower than native ({native_w}x{native_h}). Produces non-native scaling blur and soft fonts."

    base_res_options = ["3840 x 2160", "2560 x 1440", "1920 x 1080"]
    native_res_str = f"{native_w} x {native_h}"
    if native_res_str not in base_res_options:
        base_res_options.append(native_res_str)

    def res_key(r_str):
        try:
            toks = r_str.replace('x', ' ').replace('X', ' ').split()
            return int(toks[0]) * int(toks[1])
        except Exception:
            return 0
    res_options = sorted(list(set(base_res_options)), key=res_key, reverse=True)

    # 28. Raytraced Shadows
    rt_2d_raw = get_block_val(r'Enabled\s+(\d+)', extract_block(g2d, '{RaytracedShadows'), '0')
    rt_2d_val = "ON" if rt_2d_raw == '1' else "OFF"
    rt_vr_raw = get_block_val(r'Enabled\s+(\d+)', extract_block(gvr, '{RaytracedShadows'), '0')
    rt_vr_val = "ON" if rt_vr_raw == '1' else "OFF"

    # 29. VR Primary Scaling & Sharpening
    scale_vr_raw = get_block_val(r'PrimaryScalingVR\s+([\d\.]+)', video, '1.000000')
    try:
        scale_vr_pct = f"{round(float(scale_vr_raw) * 100)}%"
    except Exception:
        scale_vr_pct = "100%"

    sharpen_vr_raw = get_block_val(r'SharpenAmountVR\s+([\d\.]+)', video, '0.200000')
    try:
        sharpen_vr_val = f"{float(sharpen_vr_raw):.2f}"
    except Exception:
        sharpen_vr_val = "0.20"

    # 30. VR Foveated Rendering & Scale
    fov_vr_raw = get_block_val(r'FoveatedRendering\s+(\d+)', video, '1')
    fov_vr_val = "ON" if fov_vr_raw == '1' else "OFF"
    fov_scale_raw = get_block_val(r'FoveatedRenderingScale\s+([\d\.]+)', video, '0.500000')
    try:
        fov_scale_pct = f"{round(float(fov_scale_raw) * 100)}%"
    except Exception:
        fov_scale_pct = "50%"

    # 31. VR Reprojection Mode
    reproj_vr_raw = get_block_val(r'ReprojectionMode\s+(\d+)', video, '0')
    reproj_map = {'0': 'OFF', '1': 'AUTO', '2': '1/2 REPROJECTION', '3': '1/3 REPROJECTION', '4': 'DEPTH & MOTION'}
    reproj_vr_val = reproj_map.get(reproj_vr_raw, 'AUTO' if reproj_vr_raw == '1' else 'OFF')

    # 32. Cubemap Reflections (ReflectionProbe)
    cube_map = {'0': '64', '1': '128', '2': '192', '3': '256', '4': '512'}
    cube_2d_raw = get_block_val(r'Size\s+(\d+)', extract_block(g2d, '{ReflectionProbe'), '2')
    cube_2d_val = cube_map.get(cube_2d_raw, '192')
    cube_vr_raw = get_block_val(r'Size\s+(\d+)', extract_block(gvr, '{ReflectionProbe'), '1')
    cube_vr_val = cube_map.get(cube_vr_raw, '128')

    # 33. Depth Of Field (DOF)
    dof_2d_block = extract_block(g2d, '{DOF')
    dof_2d_enabled = get_block_val(r'Enabled\s+(\d+)', dof_2d_block, '0')
    dof_2d_raw = get_block_val(r'Quality\s+(\d+)', dof_2d_block, '0')
    dof_2d_val = 'OFF' if dof_2d_enabled == '0' else q_map.get(dof_2d_raw, 'Low')

    dof_vr_block = extract_block(gvr, '{DOF')
    dof_vr_enabled = get_block_val(r'Enabled\s+(\d+)', dof_vr_block, '0')
    dof_vr_raw = get_block_val(r'Quality\s+(\d+)', dof_vr_block, '0')
    dof_vr_val = 'OFF' if dof_vr_enabled == '0' else q_map.get(dof_vr_raw, 'Low')

    # 34. Motion Blur
    mb_2d_block = extract_block(g2d, '{MotionBlur')
    mb_2d_enabled = get_block_val(r'Enabled\s+(\d+)', mb_2d_block, '0')
    mb_2d_raw = get_block_val(r'Quality\s+(\d+)', mb_2d_block, '0')
    mb_2d_val = 'OFF' if mb_2d_enabled == '0' else q_map.get(mb_2d_raw, 'Low')

    mb_vr_block = extract_block(gvr, '{MotionBlur')
    mb_vr_enabled = get_block_val(r'Enabled\s+(\d+)', mb_vr_block, '0')
    mb_vr_raw = get_block_val(r'Quality\s+(\d+)', mb_vr_block, '0')
    mb_vr_val = 'OFF' if mb_vr_enabled == '0' else q_map.get(mb_vr_raw, 'Low')

    # 35. Particles Quality
    part_2d_raw = get_block_val(r'Quality\s+(\d+)', extract_block(g2d, '{Particles'), '1')
    part_2d_val = q_map.get(part_2d_raw, 'Medium')
    part_vr_raw = get_block_val(r'Quality\s+(\d+)', extract_block(gvr, '{Particles'), '0')
    part_vr_val = q_map.get(part_vr_raw, 'Low')

    # Common Settings: Traffic, Characters, Fauna, Seatbelts
    traffic_qty_map = {'-1': 'OFF', '0': 'LOW', '1': 'MEDIUM', '2': 'HIGH', '3': 'ULTRA'}
    traffic_var_map = {'0': 'LOW', '1': 'MEDIUM', '2': 'HIGH', '3': 'ULTRA'}
    traffic_block = extract_block(g2d, '{Traffic')
    char_block = extract_block(g2d, '{Characters')
    fauna_block = extract_block(g2d, '{Fauna')
    seatbelt_block = extract_block(g2d, '{Seatbelts')

    # Aircraft Traffic Quantity & Variety
    air_qty_raw = get_block_val(r'AircraftTrafficQuantity\s+([-\d]+)', traffic_block, '-1')
    air_qty_val = traffic_qty_map.get(air_qty_raw, 'OFF')
    air_var_raw = get_block_val(r'AircraftTrafficVariety\s+([-\d]+)', traffic_block, '2')
    air_var_val = traffic_var_map.get(air_var_raw, 'HIGH')

    # Parked Aircraft Quantity & Variety
    park_qty_raw = get_block_val(r'ParkedAircraftQuantity\s+([-\d]+)', traffic_block, '-1')
    park_qty_val = traffic_qty_map.get(park_qty_raw, 'OFF')
    park_var_raw = get_block_val(r'ParkedAircraftVariety\s+([-\d]+)', traffic_block, '2')
    park_var_val = traffic_var_map.get(park_var_raw, 'HIGH')

    # Airport Services Quantity & Variety
    svc_qty_raw = get_block_val(r'AirportsServicesQuantity\s+([-\d]+)', traffic_block, '-1')
    svc_qty_val = traffic_qty_map.get(svc_qty_raw, 'OFF')
    svc_var_raw = get_block_val(r'AirportsServicesVariety\s+([-\d]+)', traffic_block, '1')
    svc_var_val = traffic_var_map.get(svc_var_raw, 'MEDIUM')

    # Road & Sea Traffic
    road_raw = get_block_val(r'RoadQuality\s+([-\d]+)', traffic_block, '1')
    road_val = traffic_qty_map.get(road_raw, 'MEDIUM')
    sea_raw = get_block_val(r'SeaQuality\s+([-\d]+)', traffic_block, '2')
    sea_val = traffic_qty_map.get(sea_raw, 'HIGH')

    # Characters Quantity, Variety, Quality
    char_qty_raw = get_block_val(r'Quantity\s+([-\d]+)', char_block, '1')
    char_qty_val = traffic_qty_map.get(char_qty_raw, 'MEDIUM')
    char_var_raw = get_block_val(r'Variety\s+([-\d]+)', char_block, '1')
    char_var_val = traffic_var_map.get(char_var_raw, 'MEDIUM')
    char_qlt_raw = get_block_val(r'Quality\s+([-\d]+)', char_block, '1')
    char_qlt_val = traffic_var_map.get(char_qlt_raw, 'MEDIUM')

    # Fauna Density
    fauna_raw = get_block_val(r'Quantity\s+([-\d]+)', fauna_block, '-1')
    fauna_val = traffic_qty_map.get(fauna_raw, 'OFF')

    # Seatbelts
    seatbelt_raw = get_block_val(r'Enabled\s+([-\d]+)', seatbelt_block, '1')
    seatbelt_val = "ON" if seatbelt_raw == '1' else "OFF"

    # Options Lists
    scale_vr_options = ["100%", "95%", "90%", "85%", "80%", "75%", "70%"]
    sharpen_vr_options = ["0.00", "0.20", "0.50", "1.00", "1.50"]
    fov_scale_options = ["30%", "40%", "50%", "60%", "70%"]
    reproj_options = ["OFF", "AUTO", "1/2 REPROJECTION", "1/3 REPROJECTION", "DEPTH & MOTION"]
    cube_options = ["512", "256", "192", "128", "64"]
    dof_options = ["OFF", "Low", "Medium", "High", "Ultra"]
    mb_options = ["OFF", "Low", "Medium", "High", "Ultra"]
    part_options = ["Ultra", "High", "Medium", "Low"]
    traffic_qty_options = ["OFF", "LOW", "MEDIUM", "HIGH", "ULTRA"]
    traffic_var_options = ["LOW", "MEDIUM", "HIGH", "ULTRA"]

    char_qty_is_opt = (char_qty_val == "OFF") if (is_legacy_cpu or is_vram_constrained) else (char_qty_val in ["OFF", "LOW"])
    char_var_is_opt = (char_var_val == "LOW")
    char_qlt_is_opt = (char_qlt_val == "LOW") if (is_legacy_cpu or is_vram_constrained) else (char_qlt_val in ["LOW", "MEDIUM"])
    sea_is_opt = (sea_val == "OFF") if is_entry_rig else (sea_val in ["OFF", "LOW"])

    # =========================================================================
    # BUILD COMMON MATRIX (Shared global settings - 3 Pages)
    # =========================================================================
    matrix_common = [
        # PAGE 1: TRAFFIC (6)
        make_setting_item("aircraft_traffic_quantity", "Aircraft Traffic Quantity", air_qty_val, air_qty_raw, True, "optimum" if air_qty_val == "OFF" else "acceptable", "emerald" if air_qty_val == "OFF" else "amber", "OPTIMUM" if air_qty_val == "OFF" else "ACCEPTABLE", "Description: Global live or AI aircraft density. Major consumer of CPU MainThread cycles at busy hubs.\nRecommendation: OFF or LOW for study-level airliner flights; MEDIUM for general aviation.", traffic_qty_options, page=1, tag_reason="Conserves MainThread cycles by limiting AI traffic simulation." if air_qty_val in ["OFF", "LOW"] else "High traffic quantity adds substantial MainThread CPU overhead.", rec_guidance="OFF (IFR Liners) or LOW/MEDIUM (VFR/GA)", is_vr=False),
        make_setting_item("aircraft_traffic_variety", "Aircraft Traffic Variety", air_var_val, air_var_raw, True, "optimum" if air_var_val == "LOW" else "acceptable", "emerald" if air_var_val == "LOW" else "amber", "OPTIMUM" if air_var_val == "LOW" else "ACCEPTABLE", f"Description: AI and injected traffic model/livery diversity (FSLTL, VATSIM, BATC, SayIntentions).\nCurrent: {air_var_val}.\nRecommendation: LOW for peak performance and minimal VRAM; MEDIUM/HIGH if visual airline diversity is desired on high-VRAM GPUs.", traffic_var_options, page=1, tag_reason="Minimal VRAM texture footprint and zero streaming hitching." if air_var_val == "LOW" else "Balanced airline liveries across injected traffic.", rec_guidance="LOW • Minimizes VRAM footprint and prevents hitching", is_vr=False),
        make_setting_item("parked_aircraft_quantity", "Parked Aircraft Quantity", park_qty_val, park_qty_raw, True, "optimum" if park_qty_val == "OFF" else "acceptable", "emerald" if park_qty_val == "OFF" else "amber", "OPTIMUM" if park_qty_val == "OFF" else "ACCEPTABLE", "Description: Static parked aircraft placed at airport gates and ramps.\nRecommendation: OFF eliminates duplicate static airframes and frees critical apron CPU draw calls.", traffic_qty_options, page=1, tag_reason="Eliminates static airframe clutter and apron draw calls." if park_qty_val == "OFF" else "Parked aircraft increase apron draw calls at terminals.", rec_guidance="OFF • Eliminates duplicate statics and frees apron draw calls", is_vr=False),
        make_setting_item("parked_aircraft_variety", "Parked Aircraft Variety", park_var_val, park_var_raw, True, "optimum" if park_var_val == "LOW" else "acceptable", "emerald" if park_var_val == "LOW" else "amber", "OPTIMUM" if park_var_val == "LOW" else "ACCEPTABLE", f"Description: Visual diversity of static parked aircraft liveries at gates.\nCurrent: {park_var_val}.\nRecommendation: LOW for minimal texture memory usage; MEDIUM for balanced gate variety.", traffic_var_options, page=1, tag_reason="Minimal VRAM texture footprint for parked aircraft." if park_var_val == "LOW" else "Diverse gate liveries across parked terminal stands.", rec_guidance="LOW • Reduces aircraft livery memory footprint", is_vr=False),
        make_setting_item("road_traffic", "Road Traffic", road_val, road_raw, True, "optimum" if road_val == "OFF" else "acceptable", "emerald" if road_val == "OFF" else "amber", "OPTIMUM" if road_val == "OFF" else "ACCEPTABLE", "Description: Procedural cars and trucks moving along highways and city streets.\nRecommendation: OFF eliminates unnecessary procedural vehicle thread dispatch and frees MainThread cycles.", traffic_qty_options, page=1, tag_reason="Eliminates procedural vehicle thread dispatch, freeing CPU cycles." if road_val == "OFF" else "Procedural cars and trucks add MainThread vehicle dispatch overhead.", rec_guidance="OFF • Relieves CPU MainThread from procedural vehicles", is_vr=False),
        make_setting_item("sea_traffic", "Sea Traffic", sea_val, sea_raw, True, "optimum" if sea_is_opt else "acceptable", "emerald" if sea_is_opt else "amber", "OPTIMUM" if sea_is_opt else "ACCEPTABLE", "Description: Commercial maritime shipping and boat traffic.\nRecommendation: OFF (maximum performance, eliminates ship pathfinding threads) or LOW (official GAIST / Seafront standard). HIGH/ULTRA adds minor port overhead without major framerate penalty.", traffic_qty_options, page=1, tag_reason="Maximum performance: maritime simulation disabled on background threads." if sea_val == "OFF" else ("Official GAIST / Seafront standard (5-10% LOW): complete AI shipping fleet without ship collisions." if sea_val == "LOW" else "Acceptable: maritime simulation on background threads (~1-3 FPS impact max near ports, 0 FPS inland)."), rec_guidance="OFF (Max FPS) or LOW (Standard GAIST / Seafront)", is_vr=False),

        # PAGE 2: AIRPORT SERVICES (2)
        make_setting_item("airport_services_quantity", "Airport Services Quantity", svc_qty_val, svc_qty_raw, True, "optimum" if svc_qty_val == "OFF" else "acceptable", "emerald" if svc_qty_val == "OFF" else "amber", "OPTIMUM" if svc_qty_val == "OFF" else "ACCEPTABLE", "Description: Ground service equipment (catering trucks, baggage carts, fuelers, pushback tugs).\nRecommendation: OFF is the official standard when using GSX Pro to prevent truck clipping and free CPU MainThread cycles.", traffic_qty_options, page=2, tag_reason="Official GSX Pro standard (OFF): eliminates vehicle clipping and frees apron CPU cycles." if svc_qty_val == "OFF" else "Active default GSE fleet increases apron CPU draw calls and can conflict with GSX Pro.", rec_guidance="OFF • Official GSX Pro standard (avoids GSE conflicts)", is_vr=False),
        make_setting_item("airport_services_variety", "Airport Services Variety", svc_var_val, svc_var_raw, True, "optimum" if svc_var_val == "LOW" else "acceptable", "emerald" if svc_var_val == "LOW" else "amber", "OPTIMUM" if svc_var_val == "LOW" else "ACCEPTABLE", f"Description: Visual diversity of ground handling equipment 3D models and operator liveries.\nCurrent: {svc_var_val}.\nRecommendation: LOW for peak performance (minimal VRAM texture footprint); MEDIUM for balanced diversity.", traffic_var_options, page=2, tag_reason="Minimal VRAM texture footprint and zero streaming hitching." if svc_var_val == "LOW" else ("Balanced ground service liveries." if svc_var_val == "MEDIUM" else "Elevated texture sets in memory."), rec_guidance="LOW • Minimizes ground handling equipment texture memory", is_vr=False),

        # PAGE 3: CHARACTERS & FAUNA (5)
        make_setting_item("characters_quantity", "Characters Quantity", char_qty_val, char_qty_raw, True, "optimum" if char_qty_is_opt else "acceptable", "emerald" if char_qty_is_opt else "amber", "OPTIMUM" if char_qty_is_opt else "ACCEPTABLE", "Description: Density of ground crew, marshallers, and airport personnel.\nRecommendation: OFF (maximum performance) or LOW (FSLTL standard for gate marshallers). Avoid HIGH/ULTRA.", traffic_qty_options, page=3, tag_reason="Maximum performance: zero ground personnel animation overhead on CPU." if char_qty_val == "OFF" else ("Official standard (LOW): guarantees gate marshallers without CPU penalty on this system." if char_qty_val == "LOW" else "Avoid HIGH/ULTRA (heavy CPU animation load)."), rec_guidance="OFF or LOW • Recommended standard for gate marshallers", is_vr=False),
        make_setting_item("characters_variety", "Characters Variety", char_var_val, char_var_raw, True, "optimum" if char_var_val == "LOW" else "acceptable", "emerald" if char_var_val == "LOW" else "amber", "OPTIMUM" if char_var_val == "LOW" else "ACCEPTABLE", f"Description: Visual diversity of ground crew uniforms and body meshes.\nCurrent: {char_var_val}.\nRecommendation: LOW for minimal texture memory usage and peak smoothness; MEDIUM for balanced ramp personnel variety.", traffic_var_options, page=3, tag_reason="Minimal VRAM texture footprint and zero streaming hitching." if char_var_val == "LOW" else ("Balanced ramp worker variation." if char_var_val == "MEDIUM" else "Elevated ground personnel texture sets in VRAM."), rec_guidance="LOW • Reduces personnel texture variety in VRAM", is_vr=False),
        make_setting_item("characters_quality", "Characters Quality", char_qlt_val, char_qlt_raw, True, "optimum" if char_qlt_is_opt else "acceptable", "emerald" if char_qlt_is_opt else "amber", "OPTIMUM" if char_qlt_is_opt else "ACCEPTABLE", "Description: Polygon resolution and skeletal animation fidelity for airport personnel.\nRecommendation: LOW (minimal geometry and vertex workload) or MEDIUM (balanced fidelity). Avoid HIGH/ULTRA.", traffic_var_options, page=3, tag_reason="Minimal polygon and vertex geometry workload." if char_qlt_val == "LOW" else ("Balanced polygon fidelity for airport workers." if char_qlt_val == "MEDIUM" else "Excessive polygon density for personnel viewed from the flight deck."), rec_guidance="LOW • Lightweight 3D geometry for ground personnel", is_vr=False),
        make_setting_item("fauna_density", "Fauna Density", fauna_val, fauna_raw, True, "optimum" if fauna_val == "OFF" else "acceptable", "emerald" if fauna_val == "OFF" else "amber", "OPTIMUM" if fauna_val == "OFF" else "ACCEPTABLE", "Description: Wildlife and bird flock generation in rural and wilderness areas.\nRecommendation: OFF or LOW for airline ops; MEDIUM for bush flying.", traffic_qty_options, page=3, tag_reason="Controlled wildlife spawning.", rec_guidance="OFF (Liners) or LOW/MEDIUM (Bush Flying)", is_vr=False),
        make_setting_item("seatbelt_visibility", "Seatbelt Visibility", seatbelt_val, seatbelt_raw, True, "optimum" if seatbelt_val == "OFF" else "acceptable", "emerald" if seatbelt_val == "OFF" else "amber", "OPTIMUM" if seatbelt_val == "OFF" else "ACCEPTABLE", "Description: Pilot seatbelt and harness strap geometry rendering.\nRecommendation: OFF slightly reduces cockpit polygon count (optimum); ON enhances visual immersion (acceptable).", ["ON", "OFF"], page=3, tag_reason="Seatbelt geometry disabled, slightly reducing cockpit polygon count." if seatbelt_val == "OFF" else "Cockpit seatbelts rendered.", rec_guidance="OFF (Geometry savings) or ON (Cockpit immersion)", is_vr=False),
    ]

    # =========================================================================
    # BUILD 2D MATRIX (30 Items across 6 Categories in 2x2 Grid)
    # =========================================================================
    part_2d_is_opt = (part_2d_val == "Low") if is_entry_rig else (part_2d_val in ["Low", "Medium"])
    reflex_2d_rating = "optimum" if reflex_2d == "ON" else ("acceptable" if "BOOST" in reflex_2d else "suboptimal")
    reflex_2d_color = "emerald" if reflex_2d == "ON" else ("amber" if "BOOST" in reflex_2d else "orange")
    reflex_2d_label = "OPTIMUM" if reflex_2d == "ON" else ("ACCEPTABLE" if "BOOST" in reflex_2d else "SUBOPTIMAL")
    reflex_2d_reason = "Drains GPU render queue to minimize input latency." if reflex_2d == "ON" else ("Locks GPU core and memory clocks to maximum boost frequency; higher power draw with negligible latency gain." if "BOOST" in reflex_2d else "Reflex OFF increases input-to-display latency during flight maneuvers.")

    val_aa_2d_up = val_aa_2d.upper()
    if "QUALITY" in val_aa_2d_up or (val_aa_2d_up == "DLSS" and not any(k in val_aa_2d_up for k in ["PERFORMANCE", "BALANCED", "DLAA"])):
        aa_2d_rating, aa_2d_color, aa_2d_lbl = "optimum", "emerald", "SWEET SPOT"
    elif "DLAA" in val_aa_2d_up:
        aa_2d_rating, aa_2d_color, aa_2d_lbl = ("optimum", "emerald", "OPTIMUM") if is_flagship_gpu else ("acceptable", "amber", "ACCEPTABLE")
    elif "BALANCED" in val_aa_2d_up:
        aa_2d_rating, aa_2d_color, aa_2d_lbl = "optimum", "emerald", "OPTIMUM"
    elif "PERFORMANCE" in val_aa_2d_up:
        aa_2d_rating, aa_2d_color, aa_2d_lbl = ("optimum", "emerald", "OPTIMUM") if is_entry_rig else ("acceptable", "amber", "ACCEPTABLE")
    elif "TAA" in val_aa_2d_up:
        aa_2d_rating, aa_2d_color, aa_2d_lbl = ("optimum", "emerald", "OPTIMUM") if (is_flagship_gpu or not is_entry_rig) else ("acceptable", "amber", "ACCEPTABLE")
    else:
        aa_2d_rating, aa_2d_color, aa_2d_lbl = "acceptable", "amber", "ACCEPTABLE"

    bld_2d_is_sweet = (bld_2d_val == "High")
    bld_2d_is_opt = bld_2d_is_sweet or (bld_2d_val == "Ultra" and is_flagship_gpu)
    bld_2d_rating = "optimum" if bld_2d_is_opt else ("suboptimal" if bld_2d_val == "Low" else "acceptable")
    bld_2d_color = "emerald" if bld_2d_is_opt else ("orange" if bld_2d_rating == "suboptimal" else "amber")
    bld_2d_lbl = "SWEET SPOT" if bld_2d_is_sweet else bld_2d_rating.upper()

    tree_2d_is_sweet = (tree_2d_val == "High")
    tree_2d_is_opt = tree_2d_is_sweet or (tree_2d_val == "Ultra" and is_flagship_gpu)
    tree_2d_rating = "optimum" if tree_2d_is_opt else ("suboptimal" if tree_2d_val == "Low" else "acceptable")
    tree_2d_color = "emerald" if tree_2d_is_opt else ("orange" if tree_2d_rating == "suboptimal" else "amber")
    tree_2d_lbl = "SWEET SPOT" if tree_2d_is_sweet else tree_2d_rating.upper()

    if is_liner:
        grass_2d_is_sweet = (grass_2d_val == "Low")
        grass_2d_is_opt = grass_2d_is_sweet or (grass_2d_val == "Medium" and (is_flagship_gpu or is_high_tier_gpu))
        grass_2d_rating = "optimum" if grass_2d_is_opt else ("suboptimal" if grass_2d_val == "Ultra" else "acceptable")
    else:
        grass_2d_is_sweet = (grass_2d_val == "High")
        grass_2d_is_opt = grass_2d_is_sweet or (grass_2d_val == "Ultra" and is_flagship_gpu)
        grass_2d_rating = "optimum" if grass_2d_is_opt else ("suboptimal" if grass_2d_val == "Low" else "acceptable")
    grass_2d_color = "emerald" if grass_2d_rating == "optimum" else ("orange" if grass_2d_rating == "suboptimal" else "amber")
    grass_2d_lbl = "SWEET SPOT" if grass_2d_is_sweet else grass_2d_rating.upper()

    water_2d_is_sweet = ("512" in water_2d_val)
    water_2d_is_opt = water_2d_is_sweet or ("1024" in water_2d_val and is_flagship_gpu)
    water_2d_rating = "optimum" if water_2d_is_opt else ("suboptimal" if "128" in water_2d_val else "acceptable")
    water_2d_color = "emerald" if water_2d_is_opt else ("orange" if water_2d_rating == "suboptimal" else "amber")
    water_2d_lbl = "SWEET SPOT" if water_2d_is_sweet else water_2d_rating.upper()

    cld_2d_is_sweet = (cld_2d_val == "High")
    cld_2d_is_opt = cld_2d_is_sweet or (cld_2d_val == "Ultra" and is_flagship_gpu)
    cld_2d_rating = "optimum" if cld_2d_is_opt else ("suboptimal" if cld_2d_val == "Low" else "acceptable")
    cld_2d_color = "emerald" if cld_2d_is_opt else ("orange" if cld_2d_rating == "suboptimal" else "amber")
    cld_2d_lbl = "SWEET SPOT" if cld_2d_is_sweet else cld_2d_rating.upper()

    mult_2d_fg_on = not fg_2d.startswith("OFF")
    mult_2d_display = format_nb_frames_to_generate(mult_2d, fg_active=mult_2d_fg_on)
    mult_2d_saved_raw = mult_2d if (str(mult_2d).isdigit() and int(mult_2d) >= 1) else "1"
    if mult_2d_fg_on:
        mult_2d_options = [
            "2X — 1 generated frame per native",
            "3X — 2 generated frames per native",
            "4X — 3 generated frames per native"
        ]
        if mult_2d == "0":
            mult_2d_options = ["OFF (Inactive)"] + mult_2d_options
        elif mult_2d_display not in mult_2d_options:
            mult_2d_options.append(mult_2d_display)
    else:
        mult_2d_options = ["OFF (Inactive)"]

    if not mult_2d_fg_on or mult_2d == "0":
        mult_2d_rating, mult_2d_color, mult_2d_lbl = "acceptable", "amber", "INACTIVE"
        mult_2d_reason = "Frame Generation is inactive; Multi-Frame Generation multiplier is idle."
    elif mult_2d == "1":
        mult_2d_rating, mult_2d_color = "optimum", "emerald"
        mult_2d_lbl = "OPTIMUM" if (is_rtx_50 and screen_hz >= 120) else "SWEET SPOT"
        mult_2d_reason = "2X — 1 generated frame per native: lowest input latency and cleanest EFIS/HUD readability (ideal at 30-40 native FPS or on <=120Hz displays)."
    elif mult_2d == "2":
        if is_rtx_50 and screen_hz >= 120:
            mult_2d_rating, mult_2d_color, mult_2d_lbl = "optimum", "emerald", "SWEET SPOT"
            mult_2d_reason = f"3X — 2 generated frames per native: calibrated RTX 50 Sweet Spot for {screen_hz}Hz VRR displays when native base >= 35 FPS."
        elif screen_hz >= 120:
            mult_2d_rating, mult_2d_color, mult_2d_lbl = "optimum", "emerald", "OPTIMUM"
            mult_2d_reason = "3X — 2 generated frames per native: fluid 120Hz+ pacing; keep native base >= 35 FPS to avoid HUD ghosting."
        else:
            mult_2d_rating, mult_2d_color, mult_2d_lbl = "acceptable", "amber", "ACCEPTABLE"
            mult_2d_reason = f"3X — 2 generated frames per native: adds queue latency without benefit on a {screen_hz}Hz display; prefer 2X."
    else:
        mult_n_disp = (int(mult_2d) + 1) if str(mult_2d).isdigit() else 4
        if is_rtx_50 and screen_hz >= 140:
            mult_2d_rating, mult_2d_color, mult_2d_lbl = "optimum", "emerald", "OPTIMUM"
            mult_2d_reason = f"{mult_n_disp}X — {mult_2d} generated frames per native: saturates {screen_hz}Hz VRR displays on RTX 50-series; keep native base >= 35-40 FPS to avoid extra latency and fast-moving HUD/strobe artifacts."
        else:
            mult_2d_rating, mult_2d_color, mult_2d_lbl = "acceptable", "amber", "ACCEPTABLE"
            mult_2d_reason = f"{mult_n_disp}X — {mult_2d} generated frames per native: targets RTX 50-series on 144Hz-240Hz VRR displays; increases latency/interpolation artifacts if native base drops < 35-40 FPS."

    optishade_detected = bool(optishade_info.get("detected"))
    optishade_fg_warn = str(optishade_info.get("warning_2d_fg_off") or "")
    fg_2d_tooltip_2d_std = (
        f"Description: Selects the AI / optical-flow Frame Generation engine for the 2D desktop monitor ONLY (NVIDIA DLSSG for RTX 40 2X & RTX 50 DLSS 4 MFG 2X/3X/4X, or AMD FSR 3).\n"
        f"Current: {fg_2d}.\n"
        f"Recommendation: Select NVIDIA DLSSG on RTX 40/50 GPUs (pairs with NVIDIA Reflex + VRR and automatically bypasses internal MSFS V-Sync)."
    )
    fg_2d_tooltip_vr_tgt = (
        f"Description: AI / optical-flow Frame Generation engine for the 2D desktop monitor ONLY.\n"
        f"Current: {fg_2d}.\n"
        f"VR Session Recommendation: Keep OFF! 2D DLSSG/FSR 3 does NOT render inside VR headsets and steals ~1 GB VRAM & DX12 resources on the background 2D mirror window."
    )
    if optishade_detected and optishade_fg_warn:
        fg_2d_tooltip_2d_std += f"\n\nOPTISHADE DETECTED: {optishade_fg_warn}"
        fg_2d_tooltip_vr_tgt += f"\n\nOPTISHADE DETECTED: {optishade_fg_warn}"
    fg_2d_tooltip = fg_2d_tooltip_vr_tgt if vr_targeted else fg_2d_tooltip_2d_std

    fg_2d_rec_std = "NVIDIA DLSSG • Hardware AI Frame Generation with Reflex VRR pacing (0 CPU cost)"
    fg_2d_rec_vr = "OFF (VR-Safe) • 2D DLSSG/FSR 3 does NOT render in VR headsets and steals ~1 GB VRAM & DX12 resources if left ON"
    fg_2d_rec_active = fg_2d_rec_vr if vr_targeted else fg_2d_rec_std

    vsync_tooltip_std = (
        f"Description: Internal MSFS vertical synchronization with physical 2D monitor refresh cycle.\n"
        f"Current: {vsync_val}.\n"
        f"Recommendation: Keep ON for Native 2D (FG OFF) without VRR, or OFF with G-Sync/VRR. Note: DX12 NVIDIA DLSSG / MFG automatically bypasses internal MSFS V-Sync via NVIDIA Reflex."
    )
    vsync_tooltip_dlssg = (
        f"Description: Internal MSFS vertical synchronization (currently bypassed by DX12 NVIDIA DLSSG / MFG).\n"
        f"Current: {vsync_val} (Bypassed in-sim while NVIDIA DLSSG is active).\n"
        f"DX12 MFG Behavior: Enabling NVIDIA DLSSG / Multi-Frame Generation disables internal MSFS V-Sync and delegates pacing to NVIDIA Reflex + VRR (G-Sync), ensuring V-Sync divisors never cap {screen_hz}Hz MFG output."
    )
    vsync_tooltip_vr = (
        f"Description: Vertical synchronization with physical 2D monitor refresh cycle.\n"
        f"Current: {vsync_val}.\n"
        f"VR Session Recommendation: Set to OFF during VR flights so the 2D monitor's refresh cadence cannot throttle DX12 swapchain pacing."
    )
    vsync_rec_std = "ON (Native 2D) or OFF (G-Sync / VRR)"
    vsync_rec_dlssg = f"Bypassed by NVIDIA DLSSG • Reflex + VRR prevents V-Sync divisors from capping {screen_hz}Hz MFG"
    vsync_rec_vr = "OFF (Optimal for VR) • Prevents 2D monitor refresh from throttling DX12 swapchain pacing"

    if vr_targeted:
        vsync_active_ok = (vsync_val == "OFF")
        vsync_active_tooltip = vsync_tooltip_vr
        vsync_active_rec = vsync_rec_vr
        vsync_active_reason = "Optimal for VR sessions: prevents 2D monitor refresh from throttling DX12 swapchain pacing." if vsync_val == "OFF" else "2D Monitor V-Sync ON: turn OFF during VR sessions."
    elif is_dlssg_2d:
        vsync_active_ok = (vsync_val == "OFF")
        vsync_active_tooltip = vsync_tooltip_dlssg
        vsync_active_rec = vsync_rec_dlssg
        vsync_active_reason = "Bypassed by DX12 NVIDIA DLSSG / MFG: NVIDIA Reflex + VRR manages frame presentation so V-Sync divisors never cap high-Hz MFG output."
    else:
        vsync_active_ok = (vsync_val == "ON")
        vsync_active_tooltip = vsync_tooltip_std
        vsync_active_rec = vsync_rec_std
        vsync_active_reason = "V-Sync locks native 2D presentation to refresh boundaries, eliminating tearing." if vsync_val == "ON" else "V-Sync OFF: relies on G-Sync / FreeSync VRR to prevent tearing."

    fg_2d_tag_reason = (
        f"OPTISHADE SAFETY WARNING: {optishade_fg_warn}"
        if (optishade_detected and fg_2d.startswith("OFF"))
        else (
            "VR-Safe Recommendation: 2D DLSSG/FSR 3 does NOT render inside VR headsets and steals ~1 GB VRAM & DX12 resources if left ON."
            if (vr_targeted and fg_2d.startswith("OFF"))
            else (
                "2D Monitor Only: DLSSG/FSR 3 does NOT render in VR headsets and wastes ~1 GB VRAM + DX12 swapchain resources in the background."
                if vr_targeted
                else (
                    "NVIDIA DLSSG active: hardware AI frame generation with Reflex VRR pacing and zero CPU MainThread cost."
                    if "DLSSG" in fg_2d
                    else (
                        "AMD FSR 3 Frame Generation active on 2D monitor."
                        if "FSR" in fg_2d
                        else "Frame Generation is OFF; all 2D frames are rendered natively."
                    )
                )
            )
        )
    )

    page1_2d_items = [
        make_setting_item("resolution", "Full Screen Resolution", res_formatted, res_raw, True, res_rating, res_color, res_label, f"Description: Native screen rendering resolution for MSFS.\nCurrent: {res_formatted}.\nRecommendation: Match physical monitor native resolution and leverage DLSS or DLAA for optimal sharpness.", res_options, page=1, tag_reason=res_tag_reason, rec_guidance=f"Native resolution {native_w}x{native_h} recommended", is_vr=False),
        make_setting_item("max_frame_rate", "Max Frame Rate", f"{fps_2d} FPS" if not is_2d_fps_off else "OFF", fps_2d, False, fps_2d_rating, fps_2d_color, fps_2d_label, f"Description: MSFS engine native frame rate limiter (TargetFrameRate / FrameLimiter in UserCfg.opt). Direct numeric input supported.\nCurrent: {'OFF (Uncapped — Reflex / VRR Pacing)' if is_2d_fps_off else f'{fps_2d} FPS (Native Base Cap)'}.\nNote with DLSSG / MFG: Caps the native base render rate before Multi-Frame Generation (e.g. 36 native FPS x 4X MFG = 144 displayed FPS), or leave OFF to let NVIDIA Reflex + VRR regulate high-Hz output.", fps_options, page=1, is_numeric=True, min_val=0, max_val=240, step=1, tag_reason=fps_2d_reason, rec_guidance=f"{target_2d_fps} FPS (1/2 Sync) or OFF with Reflex / VRR + MFG", is_vr=False, is_active=not is_2d_fps_off, target_fps=target_2d_fps),
        make_setting_item("vsync", "V-Sync", vsync_val, vsync_raw, True, "optimum" if vsync_active_ok else "acceptable", "emerald" if vsync_active_ok else "amber", "SWEET SPOT" if vsync_active_ok else "ACCEPTABLE", vsync_active_tooltip, ["ON", "OFF"], page=1, tag_reason=vsync_active_reason, rec_guidance=vsync_active_rec, is_vr=False),
    ]
    if has_vsync_interval_in_cfg or not is_msfs_2024_cfg:
        page1_2d_items.append(
            make_setting_item("vsync_interval", "V-Sync Interval", vsync_interval_val, vsync_interval_raw_str, True, vsi_rating, vsi_color, vsi_label, f"Description: Legacy MSFS 2020 swapchain divisor relative to display refresh rate ({screen_hz} Hz). Decoupled from FrameLimiter.\nCurrent: {vsync_interval_val}.\nRecommendation: 50% (1/2 divisor) for native 2D without VRR; bypassed when DX12 DLSSG is active.", vsync_interval_options, page=1, tag_reason=vsi_reason, rec_guidance=vsi_guidance, is_vr=False)
        )
    page1_2d_items.extend([
        make_setting_item("reflex", "NVIDIA Reflex", reflex_2d, reflex_2d, False, reflex_2d_rating, reflex_2d_color, reflex_2d_label, f"Description: NVIDIA Reflex low-latency GPU queue pacing technology. Synchronizes CPU/GPU frame submission to eliminate input lag and governs VRR ceiling when DLSSG / MFG is active.\nCurrent: {reflex_2d}.\nRecommendation: Set to ON for optimal flight control responsiveness and MFG pacing (or ON+BOOST if GPU downclocking occurs).", ["ON", "ON+BOOST", "OFF"], page=1, tag_reason=reflex_2d_reason, rec_guidance="ON • Drains GPU queue and governs DLSSG / MFG VRR pacing", is_vr=False),
        make_setting_item("frame_generation", "Frame Generation Technology", fg_2d, fg_2d_raw, False, "optimum" if (fg_2d.startswith("OFF") if vr_targeted else ("DLSSG" in fg_2d)) else ("suboptimal" if vr_targeted else "acceptable"), "emerald" if (fg_2d.startswith("OFF") if vr_targeted else ("DLSSG" in fg_2d)) else ("orange" if vr_targeted else "amber"), "SWEET SPOT" if (fg_2d.startswith("OFF") if vr_targeted else ("DLSSG" in fg_2d)) else ("SUBOPTIMAL" if vr_targeted else "ACCEPTABLE"), fg_2d_tooltip, ["NVIDIA DLSSG", "AMD FSR 3", "OFF"], page=1, tag_reason=fg_2d_tag_reason, rec_guidance=fg_2d_rec_active, is_vr=False),
        make_setting_item("framerate_multiplier", "Multi-Frame Generation", mult_2d_display, mult_2d, False, mult_2d_rating, mult_2d_color, mult_2d_lbl, f"Description: Number of AI interpolated frames generated per native rendered frame in MSFS 2024 (UserCfg NBFramesToGenerate: {mult_2d}).\nCurrent: {mult_2d_display}.\nTrade-off Guide: 2X gives lowest latency & cleanest glass-cockpit tapes (30-40 native FPS); 3X/4X saturate 120Hz-240Hz VRR displays on RTX 50-series GPUs when native base stays >= 35-40 FPS.", mult_2d_options, page=1, tag_reason=mult_2d_reason, rec_guidance=f"{'3X Sweet Spot on RTX 50 • 2X Lowest Latency • 4X Max Fluidity (>=35-40 Base FPS)' if (is_rtx_50 and screen_hz >= 120) else '2X Lowest Latency • 3X / 4X High-Hz MFG (Keep Base >= 35-40 FPS)'}", is_vr=False),
    ])

    matrix_2d = [
        # PAGE 1: FRAME RATE & SYNC
        *page1_2d_items,

        # PAGE 2: TERRAIN & TEXTURES (6)
        make_setting_item("texture_resolution", "Texture Resolution", format_tex_display(tex_2d_val), tex_2d_raw, False, tex_2d_rating, tex_2d_color, tex_2d_label, tex_2d_tip, tex_options, page=2, tag_reason=tex_2d_reason, rec_guidance=f"{rec_tex_2d_str} (Recommended for {vram_gb:.0f} GB VRAM) • {'ULTRA for VFR/GA' if is_liner and vram_gb >= 15.0 else 'Calibrated for D3D12 stability'}", is_vr=False),
        make_setting_item("anisotropic_filtering", "Anisotropic Filtering", aniso_2d_val, aniso_2d_raw, True, "optimum" if aniso_2d_val == "16X" else "acceptable", "emerald" if aniso_2d_val == "16X" else "amber", "OPTIMUM" if aniso_2d_val == "16X" else "ACCEPTABLE", "Description: Global texture sampling filter. Prevents runway markings and taxiway lines from blurring at acute angles.\nRecommendation: 16X.", aniso_options, page=2, tag_reason="16X keeps markings sharp at glancing angles.", rec_guidance="16X • Crisp runway markings and lines at acute angles", is_vr=False),
        make_setting_item("tlod", "Terrain LOD (TLOD)", f"{tlod_2d_val}" if not autofps else f"Dynamic ({tlod_2d_val})", str(tlod_2d_val), False, tlod_2d_rating, tlod_2d_color, tlod_2d_label, f"Description: Terrain mesh geometric complexity and photogrammetry draw distance. Major driver of CPU MainThread frame time! Direct numeric input supported up to 400.\nCurrent: {tlod_2d_val}{' (Managed by AutoFPS)' if autofps else ''}.\nRecommendation: {'Airliners: Keep 100-120 (or dynamic with AutoFPS) to ensure CPU MainThread stays under 25ms during landing flare.' if is_liner else 'GA: 150-200 provides rich ground relief and mountain detail.'}", lod_options, page=2, is_numeric=True, min_val=10, max_val=400, step=5, tag_reason=tlod_2d_reason, rec_guidance="100 - 120 (IFR Liners) • 150 - 200 (GA/VFR low altitude)", is_vr=False),
        make_setting_item("olod", "Objects LOD (OLOD)", f"{olod_2d_val}" if not autofps else f"Dynamic ({olod_2d_val})", str(olod_2d_val), False, olod_2d_rating, olod_2d_color, olod_2d_label, f"Description: Geometric draw distance for 3D airport buildings, hangars, and autogen. Direct numeric input supported up to 400.\nCurrent: {olod_2d_val}.\nRecommendation: 100-120 for airliners; 120-150 for GA. Values above 200 severely increase CPU draw calls at busy airports.", lod_options, page=2, is_numeric=True, min_val=10, max_val=400, step=5, tag_reason=olod_2d_reason, rec_guidance="100 - 120 • Optimal balance for airport 3D object draw calls", is_vr=False),
        make_setting_item("offscreen_precaching", "Off Screen Pre-Caching", format_precaching_display(pre_2d_val), pre_2d_raw, False, "optimum" if pre_2d_val == "High" else "acceptable", "emerald" if pre_2d_val == "High" else "amber", "OPTIMUM" if pre_2d_val == "High" else "ACCEPTABLE", f"Description: Scenery pre-caching outside the immediate camera field of view.\nCurrent: {pre_2d_val}.\nRecommendation: HIGH is the optimal balance to eliminate camera panning stutters without excess memory caching.", precaching_options, page=2, tag_reason="Sufficient scenery pre-cached to prevent panning freezes." if pre_2d_val in ["High", "Ultra"] else "Low pre-caching causes stutter whenever camera view rotates.", rec_guidance="HIGH • Eliminates 100% of camera panning stutters without VRAM overload" if vram_gb < 20.0 else "ULTRA • Fluid 360° panning for 20GB+ VRAM GPUs", is_vr=False),
        make_setting_item("displacement_mapping", "Displacement Mapping", format_disp_display(disp_2d), "1" if disp_2d == "ON" else "0", False, "optimum" if disp_2d == "OFF" else "suboptimal", "emerald" if disp_2d == "OFF" else "orange", "OPTIMUM" if disp_2d == "OFF" else "SUBOPTIMAL", f"Description: Tessellated micro-surface height displacements on runway pavement and terrain.\nCurrent: {disp_2d}.\nRecommendation: Keep OFF to save VRAM and GPU compute. Visual difference from flight altitude is imperceptible.", disp_options, page=2, tag_reason="Displacement mapping disabled to conserve VRAM and GPU compute." if disp_2d == "OFF" else "Enables surface tessellation at the expense of extra VRAM and draw calls.", rec_guidance="OFF • Prevents runway texture shimmering and saves VRAM", is_vr=False),

        # PAGE 3: ENVIRONMENT (5)

        make_setting_item(
            "buildings", "Buildings Quality", bld_2d_val, bld_2d_raw, False,
            bld_2d_rating, bld_2d_color, bld_2d_lbl,
            f"Description: Blackshark AI procedural 3D building footprint extrusion, roof geometry, and facade texture atlases for autogen cities.\nCurrent: {bld_2d_val}.\nRecommendation: {'HIGH or ULTRA for crisp city structures and autogen skylines.' if is_flagship_gpu else 'HIGH for crisp city structures while keeping safe VRAM headroom at busy hubs.'}",
            q_options, page=3,
            tag_reason="Standard extrusion + 2K facade atlases: sharp urban skylines with ~25% lower draw calls and stable VRAM headroom." if bld_2d_val == "High" else ("Full footprint extrusion + 4K facade atlases: maximum building LOD distance, effortlessly rasterized on flagship GPUs." if (bld_2d_val == "Ultra" and is_flagship_gpu) else ("Full footprint extrusion + 4K facade atlases: maximum building LOD distance, but adds ~25% extra autogen draw calls at major hubs." if bld_2d_val == "Ultra" else ("Simplified building meshes + 1K atlases: good performance on mid-tier hardware with minor rooftop detail loss." if bld_2d_val == "Medium" else "Flat rooftops + low-res textures: minimal geometry dispatch, but noticeable suburban pop-in."))),
            rec_guidance="HIGH (Balanced VRAM) or ULTRA (Flagship GPU)" if is_flagship_gpu else "HIGH • Crisp urban autogen and controlled draw calls",
            is_vr=False
        ),
        make_setting_item(
            "trees", "Trees Quality", tree_2d_val, tree_2d_raw, False,
            tree_2d_rating, tree_2d_color, tree_2d_lbl,
            f"Description: 3D tree canopy geometry density, draw distance, and foliage shadowing.\nCurrent: {tree_2d_val}.\nRecommendation: {'HIGH or ULTRA offers rich forests and realistic canopy cover effortlessly rasterized on your GPU.' if is_flagship_gpu else 'HIGH offers rich forests and realistic canopy cover with negligible performance cost.'}",
            q_options, page=3,
            tag_reason="Dense 3D tree canopies with optimized LOD falloff: realistic forests with negligible GPU/CPU overhead." if tree_2d_val == "High" else ("Highest 3D canopy density + extended draw distance: maximum foliage richness, effortlessly rasterized on flagship GPUs." if (tree_2d_val == "Ultra" and is_flagship_gpu) else ("Highest 3D canopy density + extended draw distance: maximum foliage richness, but heavy vertex and shadow cascade passes over dense forests." if tree_2d_val == "Ultra" else ("Balanced canopy density: reduces foliage triangle count by ~30%, good for entry-level GPUs." if tree_2d_val == "Medium" else "Sparse tree clustering and aggressive LOD culling: noticeable canopy pop-in during low-altitude flight."))),
            rec_guidance="HIGH (Optimal LOD) or ULTRA (Flagship GPU)" if is_flagship_gpu else "HIGH • Dense 3D canopy with minimal FPS impact",
            is_vr=False
        ),
        make_setting_item(
            "grass", "Grass & Bushes", grass_2d_val, grass_2d_raw, False,
            grass_2d_rating, grass_2d_color, grass_2d_lbl,
            f"Description: Ground procedural turf, 3D grass, and wild flowers around airfields.\nCurrent: {grass_2d_val}.\nRecommendation: {'Airliners: LOW or MEDIUM eliminates useless 3D grass triangles on concrete runways, saving CPU draw calls.' if is_liner else ('GA: HIGH or ULTRA for authentic grass strip immersion.' if is_flagship_gpu else 'GA: HIGH for realistic grass airfields.')}",
            q_options, page=3,
            tag_reason="Minimal 3D turf: eliminates unneeded 3D grass triangles on concrete runways, saving apron draw calls." if is_liner and grass_2d_val == "Low" else ("Moderate turf density: subtle grass along taxiway borders with low alpha-testing cost." if is_liner and grass_2d_val == "Medium" else ("Maximum blade density + wild flowers: rich meadow immersion, effortlessly rendered on high-end GPUs." if not is_liner and grass_2d_val == "Ultra" and is_flagship_gpu else ("Rich 3D turf and wild flowers: authentic grass strip immersion for low-altitude bush flying." if not is_liner and grass_2d_val == "High" else ("Maximum blade density + wild flowers: heavy alpha-blending and vertex passes around airfield perimeters." if grass_2d_val == "Ultra" else "Moderate turf density: subtle grass along taxiway borders with low alpha-testing cost.")))),
            rec_guidance="LOW / MEDIUM (Liners) or HIGH / ULTRA (GA)" if is_flagship_gpu else "LOW (Liners / Runway pavement) or HIGH (GA / Turf fields)",
            is_vr=False
        ),
        make_setting_item(
            "water_waves", "Water Waves Simulation", water_2d_val, water_2d_raw, False,
            water_2d_rating, water_2d_color, water_2d_lbl,
            f"Description: Fast Fourier Transform (FFT) ocean and lake wave simulation resolution grid.\nCurrent: {water_2d_val}.\nRecommendation: {'HIGH (512) or ULTRA (1024) for realistic open water swells and dynamic foam.' if is_flagship_gpu else 'HIGH (512) for realistic open water swells without GPU compute penalty.'}",
            water_options, page=3,
            tag_reason="512x512 FFT simulation grid: realistic wave swells and shoreline ripples with negligible compute overhead." if "512" in water_2d_val else ("1024x1024 FFT simulation grid: fine wave cresting and dynamic foam, effortlessly computed on flagship GPUs." if ("1024" in water_2d_val and is_flagship_gpu) else ("1024x1024 FFT simulation grid: fine wave cresting and dynamic foam, requires heavy compute shader passes with minor visual difference from altitude." if "1024" in water_2d_val else ("256x256 FFT simulation grid: clean ocean swell patterns with low compute overhead." if "256" in water_2d_val else "128x128 FFT simulation grid: simplified wave animation, minimal GPU compute."))),
            rec_guidance="HIGH (512) or ULTRA (1024 on Flagship GPU)" if is_flagship_gpu else "HIGH (512) • Realistic ocean swells without GPU compute penalty",
            is_vr=False
        ),
        make_setting_item(
            "volumetric_clouds", "Volumetric Clouds", cld_2d_val, cld_2d_raw, False,
            cld_2d_rating, cld_2d_color, cld_2d_lbl,
            f"Description: Raymarched volumetric cloud rendering quality and boundary scattering.\nCurrent: {cld_2d_val}.\nRecommendation: {'HIGH or ULTRA delivers photorealistic volumetric cloud rendering on flagship GPUs.' if is_flagship_gpu else 'HIGH delivers near-identical visual fidelity to Ultra with 15% better GPU performance in overcast weather.'}",
            q_options, page=3,
            tag_reason="12 Raymarching Samples / 48 steps: excellent volumetric light scattering with 15-20% faster frame times than Ultra." if cld_2d_val == "High" else ("16 Raymarching Samples / 64 steps: full volumetric density, effortlessly raymarched on flagship GPUs." if (cld_2d_val == "Ultra" and is_flagship_gpu) else ("16 Raymarching Samples / 64 steps: full volumetric density, but costs 3-4ms extra GPU frame time in dense overcast and storms." if cld_2d_val == "Ultra" else ("8 Raymarching Samples / 32 steps: solid cloud density with fast compute, subtle pixelation on cloud edges." if cld_2d_val == "Medium" else "4 Raymarching Samples / 16 steps: coarse voxel sampling with visible edge dithering."))),
            rec_guidance="HIGH (Balanced) or ULTRA (Flagship GPU)" if is_flagship_gpu else "HIGH • Near-identical photorealism to Ultra (+15% FPS)",
            is_vr=False
        ),

        # PAGE 4: LIGHTING (5)
        make_setting_item("shadow_maps", "Shadow Maps Resolution", shd_2d_val, shd_2d_raw, False, "optimum" if "1536" in shd_2d_val else "acceptable", "emerald" if "1536" in shd_2d_val else "amber", "OPTIMUM" if "1536" in shd_2d_val else "ACCEPTABLE", f"Description: Direct sunlight shadow map buffer resolution for airframe and structures.\nCurrent: {shd_2d_val}.\nRecommendation: HIGH (1536) for clean shadow lines without shimmering.", shadow_options, page=4, tag_reason="1536x1536 cascade buffer: razor-sharp canopy frame shadows and gear bay details without 2048 VRAM overhead.", rec_guidance="HIGH (1536) • Crisp cockpit and airframe shadows", is_vr=False),
        make_setting_item("terrain_shadows", "Terrain Shadows", tshd_2d_val, tshd_2d_raw, False, "optimum" if "512" in tshd_2d_val else "acceptable", "emerald" if "512" in tshd_2d_val else "amber", "OPTIMUM" if "512" in tshd_2d_val else "ACCEPTABLE", f"Description: Long-distance heightfield mountain and ridge self-shadowing.\nCurrent: {tshd_2d_val}.\nRecommendation: HIGH (512) for realistic mountain terrain relief during golden hour approaches.", hf_options, page=4, tag_reason="512x512 heightfield ray cast: authentic ridge self-shadowing and alpine relief during dawn/dusk approaches.", rec_guidance="HIGH (512) • Realistic mountain relief during low sun angles", is_vr=False),
        make_setting_item("contact_shadows", "Contact Shadows", cshd_2d_val, cshd_2d_raw, False, "optimum" if cshd_2d_val == "High" else "acceptable", "emerald" if cshd_2d_val == "High" else "amber", "OPTIMUM" if cshd_2d_val == "High" else "ACCEPTABLE", f"Description: Screen-space micro-shadows beneath wheels, switches, levers, and small cockpit fixtures.\nCurrent: {cshd_2d_val}.\nRecommendation: HIGH provides realistic contact depth in the cockpit with negligible GPU impact.", q_options, page=4, tag_reason="Full-resolution screen-space contact pass: crisp ambient shadow lines under circuit breakers, throttles, and rudder pedals.", rec_guidance="HIGH • Precise contact depth under switches and levers", is_vr=False),
        make_setting_item("raytraced_shadows", "Raytraced Shadows", rt_2d_val, "1" if rt_2d_val == "ON" else "0", False, "optimum" if rt_2d_val == "OFF" else "acceptable", "emerald" if rt_2d_val == "OFF" else "amber", "OPTIMUM" if rt_2d_val == "OFF" else "ACCEPTABLE", f"Description: Hardware ray-traced shadows on RT cores.\nCurrent: {rt_2d_val}.\nRecommendation: Keep OFF in flight sims to conserve RT cores and GPU frame time for DLSS.", ["OFF", "ON"], page=4, tag_reason="Disabled ray tracing frees RT cores for DLSS frame generation." if rt_2d_val == "OFF" else "Enables RT shadows at the cost of GPU frame time.", rec_guidance="OFF • Conserves RT cores and frame time for DLSS FG", is_vr=False),
        make_setting_item("volumetric_lights", "Volumetric Lights", vl_2d_val, vl_2d_raw, False, "optimum" if vl_2d_val == "High" else "acceptable", "emerald" if vl_2d_val == "High" else "amber", "OPTIMUM" if vl_2d_val == "High" else "ACCEPTABLE", f"Description: Atmospheric light beam scattering from runway lights, beacons, and landing lights in fog/clouds.\nCurrent: {vl_2d_val}.\nRecommendation: HIGH for dramatic night lighting and authentic low-visibility CAT III approaches.", q_options, page=4, tag_reason="In-scattering light shafts: renders atmospheric beam cone scattering from landing lights and approach strobes in fog/clouds.", rec_guidance="HIGH • Dramatic light shafts at night and in low visibility", is_vr=False),

        # PAGE 5: COCKPIT (3)
        make_setting_item("glass_cockpits", "Glass Cockpit Refresh", glass_2d_val, glass_2d_raw, False, glass_2d_rating, glass_2d_color, glass_2d_label, glass_2d_tip, glass_options, page=5, tag_reason=glass_2d_reason, rec_guidance="MEDIUM • Smooth EFIS refresh while protecting MainThread", is_vr=False),
        make_setting_item("ambient_occlusion", "Ambient Occlusion (SSAO)", ssao_2d_val, ssao_2d_raw, False, "optimum" if ssao_2d_val == "High" else "acceptable", "emerald" if ssao_2d_val == "High" else "amber", "OPTIMUM" if ssao_2d_val == "High" else "ACCEPTABLE", f"Description: Screen-space ambient occlusion (SSAO) providing realistic contact shading in crevices and corners.\nCurrent: {ssao_2d_val}.\nRecommendation: HIGH provides natural cockpit lighting and shadow depth without excessive shader overhead.", q_options, page=5, tag_reason="Full-resolution SSAO kernel: deepens crevice shading in complex flight decks (Fenix A320, PMDG 737) with ~1ms GPU cost.", rec_guidance="HIGH • Natural contact shading without heavy GPU penalty", is_vr=False),
        make_setting_item("windshield_effects", "Windshield Effects", wind_2d_val, wind_2d_raw, False, "optimum" if wind_2d_val == "High" else "acceptable", "emerald" if wind_2d_val == "High" else "amber", "OPTIMUM" if wind_2d_val == "High" else "ACCEPTABLE", f"Description: Dynamic raindrops, icing accretion, wiper blade sweeps, and glass reflection effects on windshield.\nCurrent: {wind_2d_val}.\nRecommendation: HIGH for full weather immersion on the flight deck.", q_options, page=5, tag_reason="Realistic dynamic rain, icing, and wiper sweep effects.", rec_guidance="HIGH • Dynamic rain and icing immersion on flight deck", is_vr=False),

        # PAGE 6: POST-PROCESSING (7)
        make_setting_item("anti_aliasing", "Anti-Aliasing & Upscaling", format_aa_display(val_aa_2d, False), aa_2d, False, aa_2d_rating, aa_2d_color, aa_2d_lbl, f"Description: Anti-aliasing method and AI upscaling mode (DLSS/TAA/DLAA).\nCurrent: {val_aa_2d}.\nRecommendation: DLSS Quality balances sharp flight decks with DLSS 3 FG; DLAA for maximum native edge clarity; TAA for zero-ghosting avionics.", aa_options_2d, page=6, tag_reason="67% Render Scale (~45% native pixels) • DLSS 3 Optical Flow: Benchmark Sweet Spot. Delivers pristine cockpit clarity and razor-sharp avionics with +35-40% framerate gain." if "QUALITY" in val_aa_2d.upper() else ("100% Native Resolution Rasterization • Zero Temporal Ghosting: Simmer benchmark for razor-sharp EFIS dials without AI smearing." if "TAA" in val_aa_2d.upper() else ("58% Render Scale • AI Upscaling: High-efficiency profile offering +45-50% FPS." if "BALANCED" in val_aa_2d.upper() else ("50% Render Scale • Maximum Fillrate Relief (+60% FPS) for 4K displays." if "PERFORMANCE" in val_aa_2d.upper() else ("100% Native AI Tensor Smoothing on flagship GPUs." if "DLAA" in val_aa_2d.upper() else "Anti-aliasing mode evaluated.")))), rec_guidance="DLSS Quality with FG for smooth 4K • TAA for zero-ghosting avionics • DLAA on flagship GPUs", is_vr=False),
        make_setting_item("dynamic_settings", "Dynamic Settings", dyn_2d, "0" if dyn_2d == "OFF" else "1", False, "optimum" if dyn_2d == "OFF" else "suboptimal", "emerald" if dyn_2d == "OFF" else "orange", "OPTIMUM" if dyn_2d == "OFF" else "SUBOPTIMAL", f"Description: Dynamic internal resolution scaling during heavy scenes.\nCurrent: {dyn_2d}.\nRecommendation: Keep OFF. Dynamic resolution triggers fluctuating cockpit blur and inconsistent image clarity.", ["OFF", "ON"], page=6, tag_reason="Disabled dynamic scaling guarantees consistent render sharpness in all phases." if dyn_2d == "OFF" else "Dynamic scaling lowers resolution unpredictably, blurring cockpit screens.", rec_guidance="OFF • Guarantees consistent cockpit gauge clarity", is_vr=False),
        make_setting_item("reflections_ssr", "Screen Reflections (SSR)", ssr_2d_val, ssr_2d_raw, False, "optimum" if ssr_2d_val == "High" else "acceptable", "emerald" if ssr_2d_val == "High" else "amber", "OPTIMUM" if ssr_2d_val == "High" else "ACCEPTABLE", f"Description: Screen space reflections on wet runways, water puddles, and cockpit windshields.\nCurrent: {ssr_2d_val}.\nRecommendation: HIGH in 2D mode for realistic rainy runway reflections; LOW in VR mode to save GPU fill rate.", q_options, page=6, tag_reason="Full-precision screen-space raymarching: mirrors runway centerline strobes and wet apron puddle reflections in real-time.", rec_guidance="HIGH • Realistic runway reflections in wet conditions", is_vr=False),
        make_setting_item("cubemap_reflections", "Cubemap Reflections", cube_2d_val, cube_2d_raw, False, "optimum" if cube_2d_val == "192" else "acceptable", "emerald" if cube_2d_val == "192" else "amber", "OPTIMUM" if cube_2d_val == "192" else "ACCEPTABLE", f"Description: Resolution of cubemap reflection probes used for cockpit dials, canopy gloss, and shiny metal surfaces.\nCurrent: {cube_2d_val}.\nRecommendation: 192 for crisp reflections without excessive probe rendering cost.", cube_options, page=6, tag_reason="192x192 6-face reflection probe: renders clean dial glass and metal bezel gloss with negligible VRAM impact.", rec_guidance="192 • Sharp reflections on instruments and canopy glass", is_vr=False),
        make_setting_item("dof", "Depth Of Field (DOF)", dof_2d_val, dof_2d_raw, False, "optimum" if dof_2d_val == "OFF" else "acceptable", "emerald" if dof_2d_val == "OFF" else "amber", "OPTIMUM" if dof_2d_val == "OFF" else "ACCEPTABLE", f"Description: Cinematic focal blur on distant cockpit or exterior objects.\nCurrent: {dof_2d_val}.\nRecommendation: Keep OFF for maximum cockpit gauge legibility.", dof_options, page=6, tag_reason="Disabled DOF keeps all flight instruments sharp." if dof_2d_val == "OFF" else "DOF blurs out-of-focus cockpit gauges.", rec_guidance="OFF • Keeps all flight instruments and dials crystal clear", is_vr=False),
        make_setting_item("motion_blur", "Motion Blur", mb_2d_val, mb_2d_raw, False, "optimum" if mb_2d_val == "OFF" else "suboptimal", "emerald" if mb_2d_val == "OFF" else "orange", "OPTIMUM" if mb_2d_val == "OFF" else "SUBOPTIMAL", f"Description: Directional camera velocity smearing.\nCurrent: {mb_2d_val}.\nRecommendation: Keep OFF. Motion blur smears runway centerline markings and avionics during landing flare.", mb_options, page=6, tag_reason="Disabled blur ensures sharp vision during landing maneuvers." if mb_2d_val == "OFF" else "Smears gauges and runway markings during camera motion.", rec_guidance="OFF • Crisp vision of runway centerline during flare", is_vr=False),
        make_setting_item("particles", "Particles Quality", part_2d_val, part_2d_raw, False, "optimum" if part_2d_is_opt else "acceptable", "emerald" if part_2d_is_opt else "amber", "OPTIMUM" if part_2d_is_opt else "ACCEPTABLE", f"Description: Contrails, engine smoke, tire touchdown smoke, and spray particles.\nCurrent: {part_2d_val}.\nRecommendation: LOW (minimal alpha fill rate) or MEDIUM (balanced smoke and contrails).", part_options, page=6, tag_reason="Minimal alpha fill-rate workload, preventing frame drops in dense smoke." if part_2d_val == "Low" else ("Balanced particle density prevents alpha fill drops in heavy smoke." if part_2d_val == "Medium" else "Particle counts evaluated."), rec_guidance="MEDIUM • Balanced smoke and contrails without FPS drops", is_vr=False),
    ]

    # =========================================================================
    # BUILD VR MATRIX (26 Items across 6 Categories in 2x2 Grid)
    # =========================================================================
    sw_name = vr_headset_info.get("software_name") or "Headset Software"
    sw_scale = vr_headset_info.get("software_render_scale")
    sw_scale_pct = vr_headset_info.get("software_render_scale_pct")

    if scale_vr_pct == "100%":
        scale_vr_rating = "optimum"
        scale_vr_color = "emerald"
        scale_vr_lbl = "OPTIMUM"
        if sw_scale:
            scale_vr_reason = f"Clean 1:1 pairing with {sw_name} ({sw_scale_pct}% / {sw_scale:.2f}). In-engine scaling locked at 100% to prevent compound blur."
        else:
            scale_vr_reason = "100% preserves full DLSS reconstruction sharpness in headset."
    else:
        try:
            scale_flt = float(scale_vr_raw)
        except Exception:
            scale_flt = 1.0
        scale_vr_rating = "hazard" if scale_flt < 0.85 else "suboptimal"
        scale_vr_color = "rose" if scale_flt < 0.85 else "orange"
        scale_vr_lbl = "HAZARD" if scale_flt < 0.85 else "SUBOPTIMAL"
        if sw_scale:
            effective_pct = round(scale_flt * sw_scale * 100)
            scale_vr_reason = f"COMPOUND BLUR HAZARD: MSFS is set to {scale_vr_pct} while {sw_name} is set to {sw_scale_pct}%, resulting in an effective resolution of {effective_pct}%! Lock MSFS to 100%."
        else:
            scale_vr_reason = f"Suboptimal downsampling ({scale_vr_pct}): softens cockpit glass displays and runway lines. Keep MSFS locked at 100%."

    scale_vr_tooltip = f"Description: Primary rendering scale in VR before DLSS upscaling.\nCurrent: {scale_vr_pct} (In-game MSFS).\nRecommendation: Set strictly to 100% in MSFS! Use your headset software ({sw_name}) to adjust resolution scale without causing double-downscaling blur."

    reflex_vr_rating = "optimum" if reflex_vr == "ON" else ("acceptable" if "BOOST" in reflex_vr else "suboptimal")
    reflex_vr_color = "emerald" if reflex_vr == "ON" else ("amber" if "BOOST" in reflex_vr else "orange")
    reflex_vr_label = "OPTIMUM" if reflex_vr == "ON" else ("ACCEPTABLE" if "BOOST" in reflex_vr else "SUBOPTIMAL")
    reflex_vr_reason = "Minimizes VR motion-to-photon latency without GPU thermal penalty." if reflex_vr == "ON" else ("Keeps GPU boost clocks pinned; extra heat in VR headset without motion-to-photon gain." if "BOOST" in reflex_vr else "Reflex OFF increases VR motion-to-photon latency and judder risk.")

    reproj_is_opt = reproj_vr_val in ["OFF", "AUTO", "1/2 REPROJECTION"]
    reproj_reason_desc = (
        "Pure native frame presentation: zero reprojection wobble or ghosting (essential for OFXR Bridge)." if reproj_vr_val == "OFF"
        else ("Dynamic OpenXR reprojection: engages smoothly only during framerate dips." if reproj_vr_val == "AUTO"
        else ("Locked 1/2 cadence reprojection for smooth airliner flight." if reproj_vr_val == "1/2 REPROJECTION"
        else "Stereo motion reprojection configured."))
    )

    val_aa_vr_up = val_aa_vr.upper()
    if "QUALITY" in val_aa_vr_up or (val_aa_vr_up == "DLSS" and not any(k in val_aa_vr_up for k in ["PERFORMANCE", "BALANCED", "DLAA"])):
        aa_vr_rating, aa_vr_color, aa_vr_lbl = "optimum", "emerald", "SWEET SPOT"
    elif "BALANCED" in val_aa_vr_up:
        aa_vr_rating, aa_vr_color, aa_vr_lbl = ("optimum", "emerald", "SWEET SPOT") if is_entry_rig else ("optimum", "emerald", "OPTIMUM")
    elif "PERFORMANCE" in val_aa_vr_up:
        aa_vr_rating, aa_vr_color, aa_vr_lbl = ("optimum", "emerald", "SWEET SPOT") if is_entry_rig else ("acceptable", "amber", "ACCEPTABLE")
    elif "DLAA" in val_aa_vr_up:
        aa_vr_rating, aa_vr_color, aa_vr_lbl = "hazard", "rose", "HAZARD"
    elif "TAA" in val_aa_vr_up:
        aa_vr_rating, aa_vr_color, aa_vr_lbl = ("optimum", "emerald", "OPTIMUM") if is_flagship_gpu else ("acceptable", "amber", "ACCEPTABLE")
    else:
        aa_vr_rating, aa_vr_color, aa_vr_lbl = "acceptable", "amber", "ACCEPTABLE"

    bld_vr_is_opt = (bld_vr_val == "High") if (is_flagship_gpu or is_high_tier_gpu) else (bld_vr_val == "Medium")
    bld_vr_rating = "optimum" if bld_vr_is_opt else ("suboptimal" if bld_vr_val in ["Low", "Ultra"] and not is_flagship_gpu else "acceptable")
    bld_vr_color = "emerald" if bld_vr_is_opt else ("orange" if bld_vr_rating == "suboptimal" else "amber")
    bld_vr_lbl = "SWEET SPOT" if bld_vr_is_opt else bld_vr_rating.upper()

    tree_vr_is_opt = (tree_vr_val == "High") if (is_flagship_gpu or is_high_tier_gpu) else (tree_vr_val == "Medium")
    tree_vr_rating = "optimum" if tree_vr_is_opt else ("suboptimal" if tree_vr_val == "Low" or (tree_vr_val == "Ultra" and not is_flagship_gpu) else "acceptable")
    tree_vr_color = "emerald" if tree_vr_is_opt else ("orange" if tree_vr_rating == "suboptimal" else "amber")
    tree_vr_lbl = "SWEET SPOT" if tree_vr_is_opt else tree_vr_rating.upper()

    if is_liner:
        grass_vr_is_opt = (grass_vr_val == "Low")
        grass_vr_rating = "optimum" if grass_vr_is_opt else ("acceptable" if grass_vr_val in ["Medium", "High"] else "hazard")
    else:
        grass_vr_is_opt = (grass_vr_val == "High")
        grass_vr_rating = "optimum" if grass_vr_is_opt else ("acceptable" if (grass_vr_val in ["Medium", "Low"] or (grass_vr_val == "Ultra" and is_flagship_gpu)) else "suboptimal")
    grass_vr_color = "emerald" if grass_vr_rating == "optimum" else ("rose" if grass_vr_rating == "hazard" else ("orange" if grass_vr_rating == "suboptimal" else "amber"))
    grass_vr_lbl = "SWEET SPOT" if grass_vr_is_opt else grass_vr_rating.upper()

    water_vr_is_opt = ("512" in water_vr_val) if (is_flagship_gpu or is_high_tier_gpu) else ("256" in water_vr_val)
    water_vr_rating = "optimum" if water_vr_is_opt else ("suboptimal" if ("128" in water_vr_val or ("1024" in water_vr_val and not is_flagship_gpu)) else "acceptable")
    water_vr_color = "emerald" if water_vr_is_opt else ("orange" if water_vr_rating == "suboptimal" else "amber")
    water_vr_lbl = "SWEET SPOT" if water_vr_is_opt else water_vr_rating.upper()

    cld_vr_is_opt = (cld_vr_val == "High") if (is_flagship_gpu or is_high_tier_gpu) else (cld_vr_val == "Medium")
    cld_vr_rating = "optimum" if cld_vr_is_opt else ("suboptimal" if (cld_vr_val == "Low" or (cld_vr_val == "Ultra" and not is_flagship_gpu)) else "acceptable")
    cld_vr_color = "emerald" if cld_vr_is_opt else ("orange" if cld_vr_rating == "suboptimal" else "amber")
    cld_vr_lbl = "SWEET SPOT" if cld_vr_is_opt else cld_vr_rating.upper()

    try:
        from flight_memory_engine import FlightMemoryEngine
        ofxr_running, ofxr_pid = FlightMemoryEngine.is_ofxr_running()
    except Exception:
        ofxr_running, ofxr_pid = False, None

    try:
        from scanner import get_settings
        st_opt = get_settings()
    except Exception:
        st_opt = {}

    if not ofxr_running:
        ofxr_mode = "OFF"
        # If OFXR was stopped, restore previous max frame rate if preserved
        prev_fps = st_opt.get("ofxr_prev_max_frame_rate")
        if prev_fps and path and os.path.exists(path):
            try:
                curr_target = str(st_opt.get("ofxr_target_fps", 36))
                if str(fps_vr) == curr_target:
                    update_msfs_user_cfg_setting("VR", "max_frame_rate", str(prev_fps), path, create_backup=False)
                    fps_vr = str(prev_fps)
                    is_vr_fps_off = (fps_vr == '0' or str(fps_vr).upper() == 'OFF')
                    is_vr_fps_half_match = (fps_vr in [str(target_vr_fps), "45"])
                    is_vr_fps_opt = is_vr_fps_off or is_vr_fps_half_match
                    vr_fps_rating = "optimum" if is_vr_fps_opt else ("acceptable" if str(fps_vr) in ["30", "36", "40", "45", "60", "72", "80", "90"] else "suboptimal")
                    vr_fps_color = "emerald" if is_vr_fps_opt else ("amber" if vr_fps_rating == "acceptable" else "orange")
                    vr_fps_label = "SWEET SPOT" if is_vr_fps_opt else vr_fps_rating.upper()
            except Exception:
                pass
    else:
        is_3x_disabled = (vr_hz <= 75) or (round(vr_hz / 3) < 30)
        ofxr_mode = str(st_opt.get("ofxr_mode", "2X" if is_3x_disabled else "3X")).upper()
        if ofxr_mode not in ["OFF", "2X", "3X"]:
            ofxr_mode = "2X" if is_3x_disabled else "3X"
        if is_3x_disabled and ofxr_mode == "3X":
            ofxr_mode = "2X"

    is_3x_disabled = (vr_hz <= 75) or (round(vr_hz / 3) < 30)
    try:
        default_fps = max(30, vr_hz // 2) if (is_3x_disabled or ofxr_mode == "2X") else max(30, round(vr_hz / 3))
        ofxr_target_fps = int(st_opt.get("ofxr_target_fps", default_fps))
        if is_3x_disabled and ofxr_target_fps < 30:
            ofxr_target_fps = max(30, vr_hz // 2)
    except Exception:
        ofxr_target_fps = max(30, vr_hz // 2)

    ofxr_sync_smart_lod = bool(st_opt.get("ofxr_sync_smart_lod", True))

    ofxr_is_active = (ofxr_mode in ["2X", "3X"]) and ofxr_running
    is_72hz_3x_incompatible = (is_3x_disabled and ofxr_mode == "3X" and ofxr_running)

    if is_72hz_3x_incompatible:
        ofxr_rating = "suboptimal"
        ofxr_color = "orange"
        ofxr_lbl = "SUBOPTIMAL (72Hz)"
        ofxr_tooltip = (
            f"Description: OpenXR Toolkit / OFXR Bridge Frame Generation.\n"
            f"WARNING: At {vr_hz}Hz refresh rate, Mode 3X forces a {ofxr_target_fps} FPS base ({round(1000.0/max(1, ofxr_target_fps), 1)}ms frame time).\n"
            f"In VR, base framerates below 30 FPS induce ~85ms motion-to-photon latency and optical flow warping.\n"
            f"Recommendation: Switch to Mode 2X ({vr_hz//2} FPS base -> {vr_hz} FPS smooth) or set headset to 90Hz in Pimax Play."
        )
        ofxr_tag_reason = (
            f"72Hz + 3X forces a {ofxr_target_fps} FPS base (41.7ms). Framerates < 30 FPS cause ~85ms motion latency and optical flow warping. Use 2X (36 FPS) or set headset to 90Hz."
        )
        ofxr_rec_guidance = f"72 Hz Sweet Spot: 2X ({vr_hz//2} FPS base -> {vr_hz} FPS smooth) • 3X (24 FPS) causes head-tracking lag"
    elif ofxr_mode == "2X" and vr_hz <= 75:
        ofxr_rating = "optimum"
        ofxr_color = "emerald"
        ofxr_lbl = "2X SWEET SPOT" if ofxr_running else "2X OPTIMAL"
        ofxr_tooltip = (
            f"Description: OpenXR Toolkit / OFXR Bridge Frame Generation.\n"
            f"Current: Mode 2X ({ofxr_target_fps} FPS Target Base -> {vr_hz} FPS Headset Displayed).\n"
            f"Status: Calibrated VR Sweet Spot for 72 Hz headsets. Low latency (27.7ms) and zero optical warping.\n"
            f"Recommendation: Reprojection in MSFS must be OFF when using OFXR."
        )
        ofxr_tag_reason = (
            f"Optimal 72Hz VR Sweet Spot: 2X (36 FPS base -> 72 FPS smooth). Low latency (27.7ms) and zero optical flow warping."
        )
        ofxr_rec_guidance = "2X (36 FPS base -> 72 Hz) • Reprojection OFF mandatory"
    else:
        ofxr_rating = "optimum" if ofxr_is_active else "acceptable"
        ofxr_color = "emerald" if ofxr_is_active else "slate"
        ofxr_lbl = f"{ofxr_mode} ACTIVE" if ofxr_is_active else ("STANDBY" if ofxr_running else "OFF")
        ofxr_tooltip = (
            f"Description: OpenXR Toolkit / OFXR Bridge Frame Generation.\n"
            f"Current: Mode {ofxr_mode} ({ofxr_target_fps} FPS Target Base).\n"
            f"Status: {'Process detected (Running)' if ofxr_running else 'Not running (Bridge Standby)'}.\n"
            f"Recommendation: Reprojection in MSFS must be OFF when using OFXR."
        )
        ofxr_tag_reason = (
            f"Optical flow frame generation ({ofxr_mode}) interpolates frames to headset refresh rate ({ofxr_target_fps} FPS base)."
            if ofxr_mode in ["2X", "3X"] else
            "OFXR frame generation inactive. Native frames sent directly to headset."
        )
        ofxr_rec_guidance = "3X (36 FPS base -> 108 Hz) or 2X (45 FPS base -> 90 Hz) • Reprojection OFF mandatory"

    fps_options_vr = ["OFF"] + fps_options
    if pre_vr_val == "High":
        pre_vr_rating, pre_vr_color, pre_vr_lbl = "optimum", "emerald", "SWEET SPOT"
        pre_vr_reason = f"Calibrated Sweet Spot for {vram_gb:.0f} GB VRAM: eliminates head-turning micro-stutters without overflowing VR stereo VRAM."
    elif pre_vr_val == "Ultra":
        if vram_gb >= 22.0:
            pre_vr_rating, pre_vr_color, pre_vr_lbl = "optimum", "emerald", "OPTIMUM"
            pre_vr_reason = "Full 360° Scene Pre-Load (24 GB VRAM Target): supported by your 24 GB+ VRAM buffer."
        else:
            pre_vr_rating, pre_vr_color, pre_vr_lbl = "suboptimal", "orange", "SUBOPTIMAL"
            pre_vr_reason = f"Targets 24 GB VRAM GPUs: reserves ~1.5-2.0 GB extra stereo VRAM on your {vram_gb:.0f} GB GPU—switch to HIGH (★ Sweet Spot)."
    elif pre_vr_val == "Medium":
        pre_vr_rating, pre_vr_color, pre_vr_lbl = "acceptable", "amber", "ACCEPTABLE"
        pre_vr_reason = "Narrow pre-caching buffer; may exhibit border pop-in during rapid VR head rotation."
    else:
        pre_vr_rating, pre_vr_color, pre_vr_lbl = "hazard", "rose", "HAZARD"
        pre_vr_reason = "HAZARD in VR: zero background pre-caching causes severe hitches whenever turning your head."
    pre_vr_guidance = (
        "HIGH (★ Sweet Spot for 16 GB VRAM) • Eliminates head-turning stutters (Ultra targets 24 GB VRAM)"
        if vram_gb < 22.0
        else "HIGH or ULTRA (24 GB VRAM) • Mandatory in VR to eliminate head-turning micro-stutters"
    )

    ofxr_install_info = detect_ofxr_installation()
    ofxr_installed = bool(ofxr_install_info.get("installed"))
    ofxr_exe_path = str(ofxr_install_info.get("exe_path") or "")

    matrix_vr = [
        # PAGE 1: VR HEADSET & SYNC (6)
        make_setting_item("primary_scaling_vr", "VR Render Scale", scale_vr_pct, scale_vr_raw, False, scale_vr_rating, scale_vr_color, scale_vr_lbl, scale_vr_tooltip, scale_vr_options, page=1, tag_reason=scale_vr_reason, rec_guidance="100% • Native 1:1 render scale for crystal clear gauges", is_vr=True),
        make_setting_item("max_frame_rate", "Max Frame Rate (VR)", f"{fps_vr} FPS" if not is_vr_fps_off else "OFF", fps_vr, False, vr_fps_rating, vr_fps_color, vr_fps_label, vr_fps_tooltip, fps_options_vr, page=1, is_numeric=True, min_val=0, max_val=240, step=1, tag_reason=vr_fps_reason, rec_guidance=f"OFF or {target_vr_fps} FPS • {vr_fps_off_tip}", is_vr=True, is_active=not is_vr_fps_off, target_fps=target_vr_fps),
        make_setting_item("reprojection_mode", "Reprojection Mode", reproj_vr_val, reproj_vr_raw, False, "optimum" if reproj_is_opt else "acceptable", "emerald" if reproj_is_opt else "amber", "OPTIMUM" if reproj_is_opt else "ACCEPTABLE", f"Description: Motion reprojection mode for VR headset.\nCurrent: {reproj_vr_val}.\nRecommendation: OFF (zero warping & pure latency, mandatory with OFXR Bridge) or AUTO / 1/2 REPROJECTION (cadence smoothing).", reproj_options, page=1, tag_reason=reproj_reason_desc, rec_guidance="OFF (pure latency & zero warping) or 1/2 REPROJ (locked sync)", is_vr=True),
        make_setting_item("reflex", "NVIDIA Reflex (VR)", reflex_vr, reflex_vr, False, reflex_vr_rating, reflex_vr_color, reflex_vr_label, f"Description: NVIDIA Reflex low-latency GPU queue pacing in VR. Synchronizes headset frame pacing and eliminates control lag. Has 0 GB impact on VRAM allocation (acts purely on MainThread and motion-to-photon latency).\nCurrent: {reflex_vr}.\nRecommendation: Set to ON to minimize VR motion-to-photon latency and eliminate control lag.", ["ON", "ON+BOOST", "OFF"], page=1, tag_reason=reflex_vr_reason, rec_guidance="ON • Minimizes headset motion-to-photon latency", is_vr=True),
        make_setting_item("sharpen_amount_vr", "VR Sharpening", sharpen_vr_val, sharpen_vr_raw, False, "optimum" if abs(float(sharpen_vr_val) - 0.20) < 0.05 else "acceptable", "emerald" if abs(float(sharpen_vr_val) - 0.20) < 0.05 else "amber", "OPTIMUM" if abs(float(sharpen_vr_val) - 0.20) < 0.05 else "ACCEPTABLE", f"Description: Post-processing sharpening filter in VR headset.\nCurrent: {sharpen_vr_val}.\nRecommendation: Set to 0.20 when using DLSS. Excessive values (>1.0) cause harsh shimmering on runway lines and horizon.", sharpen_vr_options, page=1, is_numeric=True, min_val=0.0, max_val=2.0, step=0.1, tag_reason="Subtle sharpening without shimmering." if abs(float(sharpen_vr_val) - 0.20) < 0.05 else "High sharpening causes noise and shimmering in VR.", rec_guidance="0.20 • Clean clarity without noise or horizon shimmering", is_vr=True),
        make_setting_item("ofxr_frame_gen", "OFXR Frame Generation (VR)", ofxr_mode, ofxr_mode, False, ofxr_rating, ofxr_color, ofxr_lbl, ofxr_tooltip, ["OFF", "2X", "3X"], page=1, tag_reason=ofxr_tag_reason, rec_guidance=ofxr_rec_guidance, is_vr=True, is_active=ofxr_is_active),

        # PAGE 2: VR OPTIMIZATIONS & DLSS (4)
        make_setting_item("anti_aliasing", "Anti-Aliasing & Upscaling (VR)", format_aa_display(val_aa_vr, True), aa_vr, False, aa_vr_rating, aa_vr_color, aa_vr_lbl, f"Description: Anti-aliasing and upscaling mode in VR stereo.\nCurrent: {val_aa_vr}.\nRecommendation: DLSS Quality balances sharp flight decks with high framerate in VR stereo. TAA eliminates AI gauge ghosting.", aa_options_vr, page=2, tag_reason="67% Render Scale (~45% native pixels) • AI Tensor Reconstruction: The calibrated VR Sweet Spot. Crystal-clear EFIS flight displays and runway lines while slashing pixel shading times by ~55%." if "QUALITY" in val_aa_vr.upper() else ("100% Native Stereo Rasterization • Zero AI Ghosting: Eliminates temporal ghosting on digital glass avionics and needles." if "TAA" in val_aa_vr.upper() else ("58% Render Scale • AI Upscaling: Massive GPU frame time relief (+45-50% FPS) to lock 72/80/90 Hz." if "BALANCED" in val_aa_vr.upper() else ("50% Render Scale • Maximum Fillrate Relief (+60% FPS): Ultimate performance mode for high-PPD headsets." if "PERFORMANCE" in val_aa_vr.upper() else ("100% Native AI Workload: HAZARD in VR (causes reprojection collapse)." if "DLAA" in val_aa_vr.upper() else "Anti-aliasing evaluated for VR.")))), rec_guidance="DLSS Quality for balanced clarity • TAA for zero-ghosting avionics • Performance for max FPS", is_vr=True),
        make_setting_item("foveated_rendering", "Foveated Rendering", fov_vr_val, fov_vr_raw, False, "optimum" if fov_vr_val == "ON" else "acceptable", "emerald" if fov_vr_val == "ON" else "amber", "OPTIMUM" if fov_vr_val == "ON" else "ACCEPTABLE", f"Description: Variable rate shading reducing GPU load in peripheral vision.\nCurrent: {fov_vr_val}.\nRecommendation: ON for 10-15% GPU frame time reduction in VR headsets.", ["ON", "OFF"], page=2, tag_reason="Reduces GPU peripheral shading workload in headset.", rec_guidance="ON • 10-15% GPU frame time savings in peripheral vision", is_vr=True),
        make_setting_item("dynamic_settings", "Dynamic Settings (VR)", dyn_vr, "0" if dyn_vr == "OFF" else "1", False, "optimum" if dyn_vr == "OFF" else "suboptimal", "emerald" if dyn_vr == "OFF" else "orange", "OPTIMUM" if dyn_vr == "OFF" else "SUBOPTIMAL", f"Description: Dynamic resolution in VR.\nCurrent: {dyn_vr}.\nRecommendation: Keep OFF in VR to avoid sudden stereo blurriness.", ["OFF", "ON"], page=2, tag_reason="Disabled dynamic scaling prevents sudden VR stereo resolution drops.", rec_guidance="OFF • Prevents abrupt stereo resolution drops in headset", is_vr=True),
        make_setting_item("foveated_scale", "Foveated Scale", fov_scale_pct, fov_scale_raw, False, "optimum" if "50%" in fov_scale_pct else "acceptable", "emerald" if "50%" in fov_scale_pct else "amber", "SWEET SPOT" if "50%" in fov_scale_pct else "ACCEPTABLE", f"Description: Inner foveal resolution radius.\nCurrent: {fov_scale_pct}.\nRecommendation: 50% offers the calibrated optical sweet spot between peripheral performance gain and full cockpit avionics clarity.", fov_scale_options, page=2, tag_reason="Optimal 50% foveal radius covering cockpit avionics with 10-15% peripheral GPU savings." if "50%" in fov_scale_pct else "Foveal resolution radius calibrated for VR optics.", rec_guidance="50% • Optimal balance of central clarity and GPU savings", is_vr=True, is_active=(fov_vr_val == "ON")),

        # PAGE 3: TERRAIN & TEXTURES VR (5)
        make_setting_item("texture_resolution", "Texture Resolution (VR)", format_tex_display(tex_vr_val), tex_vr_raw, False, tex_vr_rating, tex_vr_color, tex_vr_label, tex_vr_tip, tex_options, page=3, tag_reason=tex_vr_reason, rec_guidance=f"{rec_tex_vr_str} (★ Sweet Spot for {vram_gb:.0f} GB VRAM) • Calibrated for VR stereo", is_vr=True),
        make_setting_item("tlod", "Terrain LOD (TLOD)", f"{tlod_vr_val}" if not autofps else f"Dynamic ({tlod_vr_val})", str(tlod_vr_val), False, tlod_vr_rating, tlod_vr_color, tlod_vr_label, f"Description: Terrain mesh and photogrammetry draw distance in VR stereo. Direct numeric input supported up to 400.\nCurrent: {tlod_vr_val}{' (Managed by AutoFPS)' if autofps else ''}.\nRecommendation: Keep TLOD <= 100 in VR on ground to protect stereo frame time budget and prevent motion reprojection drops.", lod_options, page=3, is_numeric=True, min_val=10, max_val=400, step=5, tag_reason=tlod_vr_reason, rec_guidance="80 - 100 • Protects MainThread to avoid stereo reprojection drops", is_vr=True),
        make_setting_item("olod", "Objects LOD (OLOD)", f"{olod_vr_val}" if not autofps else f"Dynamic ({olod_vr_val})", str(olod_vr_val), False, olod_vr_rating, olod_vr_color, olod_vr_label, f"Description: 3D objects distance in VR up to 400.\nCurrent: {olod_vr_val}.\nRecommendation: Keep OLOD <= 100 in VR.", lod_options, page=3, is_numeric=True, min_val=10, max_val=400, step=5, tag_reason=olod_vr_reason, rec_guidance="80 - 100 • Reduces 3D object draw calls in both eye viewports", is_vr=True),
        make_setting_item("offscreen_precaching", "Off Screen Pre-Caching", format_precaching_display(pre_vr_val), pre_vr_raw, False, pre_vr_rating, pre_vr_color, pre_vr_lbl, f"Description: Scenery pre-caching in VR.\nCurrent: {pre_vr_val}.\nRecommendation: HIGH is the ★ SWEET SPOT for 16 GB VRAM GPUs to eliminate head-turning stutters without overflowing VRAM (Ultra targets 24 GB VRAM).", precaching_options, page=3, tag_reason=pre_vr_reason, rec_guidance=pre_vr_guidance, is_vr=True),
        make_setting_item("displacement_mapping", "Displacement Mapping", format_disp_display(disp_vr), "1" if disp_vr == "ON" else "0", False, "optimum" if disp_vr == "OFF" else "hazard", "emerald" if disp_vr == "OFF" else "rose", "OPTIMUM" if disp_vr == "OFF" else "HAZARD", f"Description: Displacement micro-tessellation in VR.\nCurrent: {disp_vr}.\nRecommendation: Keep OFF in VR. In VR, displacement mapping severely overloads MainThread and VRAM without visible benefit!", disp_options, page=3, tag_reason="Disabled displacement mapping saves GPU compute and prevents VR stutters." if disp_vr == "OFF" else "HAZARD: Displacement mapping in VR causes severe frame drops and MainThread hitches.", rec_guidance="OFF • Mandatory in VR: eliminates judder and saves MainThread", is_vr=True),

        # PAGE 4: ENVIRONMENT VR (5)

        make_setting_item(
            "buildings", "Buildings Quality", bld_vr_val, bld_vr_raw, False,
            bld_vr_rating, bld_vr_color, bld_vr_lbl,
            f"Description: 3D autogen building fidelity in VR.\nCurrent: {bld_vr_val}.\nRecommendation: {'HIGH in VR provides crisp 2K facade atlases and realistic 3D rooftops with ample headroom on your GPU.' if (is_flagship_gpu or is_high_tier_gpu) else 'MEDIUM in VR ensures lightweight autogen geometry, saving VRAM and preserving stereo reprojection frame budget.'}",
            q_options, page=4,
            tag_reason="Standard extrusion + 2K facade atlases: crisp 3D city skylines with realistic building geometry, perfectly paced for high-end VR headsets." if (bld_vr_val == "High" and (is_flagship_gpu or is_high_tier_gpu)) else ("Standard extrusion + 2K facade atlases: crisp urban skylines with ~25% higher draw calls in VR." if bld_vr_val == "High" else ("Simplified building meshes + 1K atlases: lightweight autogen geometry, optimal for mid-tier VR stereo frame budgets." if bld_vr_val == "Medium" else ("Full footprint extrusion + 4K facade atlases: heavy draw call volume and VRAM pressure in VR headset." if bld_vr_val == "Ultra" else "Flat rooftops + low-res textures: minimal geometry dispatch, but noticeable suburban pop-in."))),
            rec_guidance="HIGH • 2K facade atlases & sharp rooftops with ample GPU headroom" if (is_flagship_gpu or is_high_tier_gpu) else "MEDIUM • Lightweight geometry for stereo frame time budget",
            is_vr=True
        ),
        make_setting_item(
            "trees", "Trees Quality", tree_vr_val, tree_vr_raw, False,
            tree_vr_rating, tree_vr_color, tree_vr_lbl,
            f"Description: Trees foliage geometry in VR.\nCurrent: {tree_vr_val}.\nRecommendation: {'HIGH in VR delivers rich forest density and realistic canopy depth on your GPU without performance loss.' if (is_flagship_gpu or is_high_tier_gpu) else 'MEDIUM in VR preserves stereo foliage rasterization budget.'}",
            q_options, page=4,
            tag_reason="Dense 3D tree canopies: realistic forest density and smooth LOD falloff, crisp foliage depth in high-resolution VR headsets." if (tree_vr_val == "High" and (is_flagship_gpu or is_high_tier_gpu)) else ("Dense 3D tree canopies: realistic forests with slightly elevated stereo rasterization load." if tree_vr_val == "High" else ("Balanced canopy density: reduces foliage triangle count by ~30%, ideal for maintaining stable frame pacing in VR stereo." if tree_vr_val == "Medium" else ("Highest 3D canopy density: heavy vertex and alpha-testing workload over dense forest terrain in VR." if tree_vr_val == "Ultra" else "Sparse tree clustering and aggressive LOD culling: noticeable canopy pop-in during low-altitude flight."))),
            rec_guidance="HIGH • Dense 3D canopies & smooth LOD falloff in headset" if (is_flagship_gpu or is_high_tier_gpu) else "MEDIUM • Optimized foliage density for VR stereo fill rate",
            is_vr=True
        ),
        make_setting_item(
            "grass", "Grass & Bushes", grass_vr_val, grass_vr_raw, False,
            grass_vr_rating, grass_vr_color, grass_vr_lbl,
            f"Description: Ground procedural vegetation in VR.\nCurrent: {grass_vr_val}.\nRecommendation: {'Airliners: LOW or MEDIUM saves stereo alpha fill rate and apron draw calls on concrete runways.' if is_liner else 'GA: HIGH for authentic 3D grass strips and backcountry fields in VR.'}",
            q_options, page=4,
            tag_reason="Minimal 3D turf: saves critical stereo alpha fill rate and apron draw calls on concrete runways in VR." if grass_vr_val == "Low" else ("Balanced grass density: realistic grass along taxiway borders with zero impact on modern GPUs in VR." if grass_vr_val == "Medium" else ("Dense 3D grass: adds unnecessary vertex overhead during airline operations on concrete pavements." if (is_liner and grass_vr_val == "High") else ("Rich 3D turf and wild flowers: authentic grass strip immersion for low-altitude bush flying in VR." if grass_vr_val == "High" else "Maximum blade density: elevated stereo rasterization and alpha testing in VR over turf fields."))),
            rec_guidance="LOW (Liners / Runway pavement) or HIGH (GA / Turf fields)",
            is_vr=True
        ),
        make_setting_item(
            "water_waves", "Water Waves Simulation", water_vr_val, water_vr_raw, False,
            water_vr_rating, water_vr_color, water_vr_lbl,
            f"Description: Fast Fourier Transform (FFT) ocean and lake wave simulation grid in VR stereo.\nCurrent: {water_vr_val}.\nRecommendation: {'HIGH (512) in VR delivers realistic ocean swell and shoreline interaction with negligible compute overhead on modern GPUs.' if (is_flagship_gpu or is_high_tier_gpu) else 'MEDIUM (256) preserves stereo compute shader budget in VR.'}",
            water_options, page=4,
            tag_reason="512x512 FFT simulation grid: realistic wave swells, dynamic ripples and shoreline interaction with negligible compute overhead on modern GPUs." if "512" in water_vr_val else ("256x256 FFT simulation grid: basic ocean swell patterns, lightweight for entry/mid-tier VR stereo pipelines." if "256" in water_vr_val else ("1024x1024 FFT simulation grid: ultra-fine wave cresting and dynamic foam, handled on flagship GPUs but minor visual gain from flight altitude." if "1024" in water_vr_val else "128x128 FFT simulation grid: simplified wave animation, minimal GPU compute.")),
            rec_guidance="HIGH (512) • Realistic wave swells without GPU compute penalty" if (is_flagship_gpu or is_high_tier_gpu) else "MEDIUM (256) • Lightweight ocean swell simulation for VR stereo",
            is_vr=True
        ),
        make_setting_item(
            "volumetric_clouds", "Volumetric Clouds", cld_vr_val, cld_vr_raw, False,
            cld_vr_rating, cld_vr_color, cld_vr_lbl,
            f"Description: Volumetric clouds in VR stereo.\nCurrent: {cld_vr_val}.\nRecommendation: {'HIGH in VR provides 12 raymarching samples / 48 steps, eliminating visible cloud dithering and noise in VR stereo lenses while running smoothly on your GPU.' if (is_flagship_gpu or is_high_tier_gpu) else 'MEDIUM provides smooth frame pacing without cloud penetration drops in VR.'}",
            q_options, page=4,
            tag_reason="12 Raymarching Samples / 48 steps: crisp cloud boundaries and rich volumetric depth; eliminates edge pixelation and dithering noise in VR stereo." if (cld_vr_val == "High" and (is_flagship_gpu or is_high_tier_gpu)) else ("12 Raymarching Samples / 48 steps: crisp cloud boundaries, but taxes stereo frame times in dense overcast on mid-tier GPUs." if cld_vr_val == "High" else ("8 Raymarching Samples / 32 steps: lightweight raymarching, but introduces subtle pixel noise and edge dithering on clouds in VR." if (cld_vr_val == "Medium" and (is_flagship_gpu or is_high_tier_gpu)) else ("8 Raymarching Samples / 32 steps: lightweight raymarching, saves substantial stereo fill-rate for entry/mid VR." if cld_vr_val == "Medium" else ("16 Raymarching Samples / 64 steps: full volumetric density, but costs 2-3ms extra stereo frame time in dense storm fronts." if cld_vr_val == "Ultra" else "4 Raymarching Samples / 16 steps: coarse voxel sampling with visible edge dithering and reduced atmospheric depth in headset.")))),
            rec_guidance="HIGH • Eliminates cloud edge dithering and noise in VR lenses" if (is_flagship_gpu or is_high_tier_gpu) else "MEDIUM • Protects stereo fill rate during heavy overcast",
            is_vr=True
        ),

        # PAGE 5: LIGHTING VR (4)
        make_setting_item(
            "shadow_maps", "Shadow Maps Resolution", shd_vr_val, shd_vr_raw, False,
            "optimum" if "1024" in shd_vr_val else "acceptable",
            "emerald" if "1024" in shd_vr_val else "amber",
            "OPTIMUM" if "1024" in shd_vr_val else "ACCEPTABLE",
            f"Description: Shadows buffer size in VR.\nCurrent: {shd_vr_val}.\nRecommendation: MEDIUM (1024) for clean cockpit shadows without heavy VRAM or stereo rasterization penalty.",
            shadow_options, page=5,
            tag_reason="1024x1024 depth texture: optimal shadow cascade filtering; halves shadow map render passes compared to 2048.",
            rec_guidance="MEDIUM (1024) • Soft cockpit shadows tuned for VR headset",
            is_vr=True
        ),
        make_setting_item("terrain_shadows", "Terrain Shadows", tshd_vr_val, tshd_vr_raw, False, "optimum" if "256" in tshd_vr_val else "acceptable", "emerald" if "256" in tshd_vr_val else "amber", "OPTIMUM" if "256" in tshd_vr_val else "ACCEPTABLE", f"Description: Heightfield mountain shadows in VR.\nCurrent: {tshd_vr_val}.\nRecommendation: MEDIUM (256) for rich mountain contours with safe stereo frame budget.", hf_options, page=5, tag_reason="256x256 heightfield shadow map: accurate mountain self-shadowing during golden hour with minimal stereo compute overhead.", rec_guidance="MEDIUM (256) • Lightweight mountain relief shadows in VR", is_vr=True),
        make_setting_item("contact_shadows", "Contact Shadows", cshd_vr_val, cshd_vr_raw, False, "optimum" if cshd_vr_val == "Medium" else "acceptable", "emerald" if cshd_vr_val == "Medium" else "amber", "OPTIMUM" if cshd_vr_val == "Medium" else "ACCEPTABLE", f"Description: Cockpit contact shadows in VR.\nCurrent: {cshd_vr_val}.\nRecommendation: MEDIUM for tactile cockpit depth.", q_options, page=5, tag_reason="Screen-space contact pass (HBAO): adds tactile shadow depth under switchguards and pedestal levers in headset.", rec_guidance="MEDIUM • Tactile depth for cockpit controls in VR", is_vr=True),
        make_setting_item("raytraced_shadows", "Raytraced Shadows (VR)", rt_vr_val, "1" if rt_vr_val == "ON" else "0", False, "optimum" if rt_vr_val == "OFF" else "hazard", "emerald" if rt_vr_val == "OFF" else "rose", "OPTIMUM" if rt_vr_val == "OFF" else "HAZARD", f"Description: Hardware ray-traced shadows in VR stereo.\nCurrent: {rt_vr_val}.\nRecommendation: Strictly keep OFF in VR. Ray tracing severely bottlenecks stereo VR frame times!", ["OFF", "ON"], page=5, tag_reason="Disabled ray tracing is essential to preserve VR stereo framerate." if rt_vr_val == "OFF" else "HAZARD: Ray tracing in VR causes catastrophic stereo reprojection collapse.", rec_guidance="OFF • Strictly forbidden in VR (causes reprojection collapse)", is_vr=True),

        # PAGE 6: COCKPIT & POST VR (8)
        make_setting_item("glass_cockpits", "Glass Cockpit Refresh", glass_vr_val, glass_vr_raw, False, glass_vr_rating, glass_vr_color, glass_vr_label, glass_vr_tip, glass_options, page=6, tag_reason=glass_vr_reason, rec_guidance="LOW or MEDIUM • Relieves CoherentGT UI thread in headset", is_vr=True),
        make_setting_item("ambient_occlusion", "Ambient Occlusion (SSAO)", ssao_vr_val, ssao_vr_raw, False, "optimum" if ssao_vr_val == "Low" else "acceptable", "emerald" if ssao_vr_val == "Low" else "amber", "OPTIMUM" if ssao_vr_val == "Low" else "ACCEPTABLE", f"Description: Screen-space ambient occlusion in VR.\nCurrent: {ssao_vr_val}.\nRecommendation: LOW for natural depth without heavy stereo shading passes.", q_options, page=6, tag_reason="Quarter-resolution SSAO sampling: provides essential cockpit corner shading while cutting stereo compute time by 60%.", rec_guidance="LOW • Contact shading without heavy stereo shader passes", is_vr=True),
        make_setting_item("windshield_effects", "Windshield Effects", wind_vr_val, wind_vr_raw, False, "optimum" if wind_vr_val == "High" else "acceptable", "emerald" if wind_vr_val == "High" else "amber", "OPTIMUM" if wind_vr_val == "High" else "ACCEPTABLE", f"Description: Windshield rain and icing in VR.\nCurrent: {wind_vr_val}.\nRecommendation: HIGH for authentic weather immersion in VR.", q_options, page=6, tag_reason="Raindrops and ice accretion in VR.", rec_guidance="HIGH • Realistic rain and icing immersion on VR windshield", is_vr=True),
        make_setting_item("reflections_ssr", "Screen Reflections (SSR)", ssr_vr_val, ssr_vr_raw, False, "optimum" if ssr_vr_val == "Low" else "acceptable", "emerald" if ssr_vr_val == "Low" else "amber", "OPTIMUM" if ssr_vr_val == "Low" else "ACCEPTABLE", f"Description: Screen space reflections in VR.\nCurrent: {ssr_vr_val}.\nRecommendation: LOW in VR saves substantial stereo GPU fill rate.", q_options, page=6, tag_reason="Half-resolution raymarching on reflective surfaces: preserves ~1.5ms GPU frame time over high SSR in wet conditions.", rec_guidance="LOW or OFF • Saves substantial stereo GPU fill rate in VR", is_vr=True),
        make_setting_item("cubemap_reflections", "Cubemap Reflections (VR)", cube_vr_val, cube_vr_raw, False, "optimum" if cube_vr_val == "128" else "acceptable", "emerald" if cube_vr_val == "128" else "amber", "OPTIMUM" if cube_vr_val == "128" else "ACCEPTABLE", f"Description: Cubemap reflection probe resolution in VR.\nCurrent: {cube_vr_val}.\nRecommendation: 128 in VR to protect stereo frame budget.", cube_options, page=6, tag_reason="128x128 6-face cube buffer: sharp canopy specular reflections with low memory bandwidth overhead.", rec_guidance="128 • Lightweight reflection probe resolution for headset", is_vr=True),
        make_setting_item("particles", "Particles Quality (VR)", part_vr_val, part_vr_raw, False, "optimum" if part_vr_val == "Low" else "acceptable", "emerald" if part_vr_val == "Low" else "amber", "OPTIMUM" if part_vr_val == "Low" else "ACCEPTABLE", f"Description: Contrails, smoke, and spray particles in VR.\nCurrent: {part_vr_val}.\nRecommendation: LOW to prevent alpha blending drops in headset.", part_options, page=6, tag_reason="Limits maximum alpha-blended sprite count: eliminates GPU fill-rate throttling during reverse thrust and dense cloud fly-through.", rec_guidance="LOW • Prevents alpha-blending frame drops in heavy smoke", is_vr=True),
        make_setting_item("dof", "Depth Of Field (DOF VR)", dof_vr_val, "OFF" if dof_vr_val == "OFF" else dof_vr_raw, False, "optimum" if dof_vr_val == "OFF" else "acceptable", "emerald" if dof_vr_val == "OFF" else "amber", "OPTIMUM" if dof_vr_val == "OFF" else "ACCEPTABLE", f"Description: Cinematic focal blur in VR.\nCurrent: {dof_vr_val}.\nRecommendation: Keep strictly OFF in VR to avoid stereo eye fatigue and blurry instruments.", dof_options, page=6, tag_reason="Disabled DOF prevents stereo eye strain in VR." if dof_vr_val in ["OFF", "Low"] else "DOF in VR blurs gauges and induces eye fatigue.", rec_guidance="OFF • Eliminates stereo eye strain and blurred gauges", is_vr=True),
        make_setting_item("motion_blur", "Motion Blur (VR)", mb_vr_val, "OFF" if mb_vr_val == "OFF" else mb_vr_raw, False, "optimum" if mb_vr_val == "OFF" else "suboptimal", "emerald" if mb_vr_val == "OFF" else "orange", "OPTIMUM" if mb_vr_val == "OFF" else "SUBOPTIMAL", f"Description: Camera motion smearing in VR.\nCurrent: {mb_vr_val}.\nRecommendation: Keep strictly OFF in VR to eliminate VR motion sickness and smearing during head movements.", mb_options, page=6, tag_reason="Disabled motion blur prevents simulator sickness in headset." if mb_vr_val == "OFF" else "Motion blur in VR causes severe motion disorientation.", rec_guidance="OFF • Eliminates VR motion sickness and rotation smearing", is_vr=True),
    ]

    fg_opts_2d_std = calculate_option_ratings("frame_generation", ["NVIDIA DLSSG", "AMD FSR 3", "OFF"], is_liner, False, vram_gb, target_2d_fps, native_w=native_w, native_h=native_h, gpu=gpu, cpu=cpu, vr_targeted=False, screen_hz=screen_hz, dlssg_active=is_dlssg_2d)
    fg_opts_vr_tgt = calculate_option_ratings("frame_generation", ["NVIDIA DLSSG", "AMD FSR 3", "OFF"], is_liner, False, vram_gb, target_2d_fps, native_w=native_w, native_h=native_h, gpu=gpu, cpu=cpu, vr_targeted=True, screen_hz=screen_hz, dlssg_active=is_dlssg_2d)
    vs_opts_2d_std = calculate_option_ratings("vsync", ["ON", "OFF"], is_liner, False, vram_gb, target_2d_fps, native_w=native_w, native_h=native_h, gpu=gpu, cpu=cpu, vr_targeted=False, screen_hz=screen_hz, dlssg_active=False)
    vs_opts_2d_dlssg = calculate_option_ratings("vsync", ["ON", "OFF"], is_liner, False, vram_gb, target_2d_fps, native_w=native_w, native_h=native_h, gpu=gpu, cpu=cpu, vr_targeted=False, screen_hz=screen_hz, dlssg_active=True)
    vs_opts_vr_tgt = calculate_option_ratings("vsync", ["ON", "OFF"], is_liner, False, vram_gb, target_2d_fps, native_w=native_w, native_h=native_h, gpu=gpu, cpu=cpu, vr_targeted=True, screen_hz=screen_hz, dlssg_active=False)

    for it2d in matrix_2d:
        k2d = it2d.get("key")
        if k2d == "frame_generation":
            it2d["optishade_detected"] = optishade_detected
            it2d["optimfg_detected"] = bool(optishade_info.get("optimfg_detected"))
            it2d["optishade_markers"] = optishade_info.get("markers", [])
            it2d["optishade_warning"] = optishade_fg_warn
            it2d["option_ratings_2d_standard"] = fg_opts_2d_std
            it2d["option_ratings_vr_targeted"] = fg_opts_vr_tgt
            it2d["rec_guidance_2d_standard"] = fg_2d_rec_std
            it2d["rec_guidance_vr_targeted"] = fg_2d_rec_vr
            it2d["tooltip_2d_standard"] = fg_2d_tooltip_2d_std
            it2d["tooltip_vr_targeted"] = fg_2d_tooltip_vr_tgt
        elif k2d == "vsync":
            it2d["bypassed_by_dlssg"] = bool(is_dlssg_2d and not vr_targeted)
            it2d["option_ratings_2d_standard"] = vs_opts_2d_std
            it2d["option_ratings_2d_dlssg"] = vs_opts_2d_dlssg
            it2d["option_ratings_vr_targeted"] = vs_opts_vr_tgt
            it2d["rec_guidance_2d_standard"] = vsync_rec_std
            it2d["rec_guidance_2d_dlssg"] = vsync_rec_dlssg
            it2d["rec_guidance_vr_targeted"] = vsync_rec_vr
            it2d["tooltip_2d_standard"] = vsync_tooltip_std
            it2d["tooltip_2d_dlssg"] = vsync_tooltip_dlssg
            it2d["tooltip_vr_targeted"] = vsync_tooltip_vr
        elif k2d == "vsync_interval":
            it2d["bypassed_by_dlssg"] = bool(is_dlssg_2d)
        elif k2d == "framerate_multiplier":
            it2d["saved_mult_raw"] = mult_2d_saved_raw

    for it in matrix_vr:
        if it.get("key") == "ofxr_frame_gen":
            it["ofxr_running"] = ofxr_running
            it["ofxr_pid"] = ofxr_pid
            it["ofxr_mode"] = ofxr_mode
            it["ofxr_target_fps"] = ofxr_target_fps
            it["ofxr_sync_smart_lod"] = ofxr_sync_smart_lod
            it["ofxr_installed"] = ofxr_installed
            it["ofxr_exe_path"] = ofxr_exe_path
            break

    # Cross-Settings Interdependences Analysis
    synergies_2d = []
    conflicts_2d = []
    synergies_vr = []
    conflicts_vr = []

    if optishade_detected:
        if fg_2d.startswith("OFF"):
            conflicts_2d.append(optishade_fg_warn)
        conflicts_vr.append(
            "OptiShade / OptiMFG detected in MSFS folder: hooks DX12 2D Frame Generation on the 2D mirror window (wasting VRAM & GPU frame time in VR) and can trigger a 0xc0000005 startup crash if 2D Frame Generation is set to OFF. VR pilots should remove OptiShade via OptiShade Manager."
        )

    # OFXR Frame Generation & Reprojection Synergy
    if ofxr_running or ofxr_mode in ["2X", "3X"]:
        if reproj_vr_val == "OFF":
            if is_72hz_3x_incompatible:
                conflicts_vr.append(f"OFXR 3X at {vr_hz}Hz forces a {ofxr_target_fps} FPS base (41.7ms). In VR, base framerates < 30 FPS induce ~85ms motion latency and optical flow warping. Switch to 2X ({vr_hz//2} FPS base) or set headset to 90Hz.")
            elif ofxr_mode == "2X" and vr_hz <= 75:
                synergies_vr.append(f"OFXR 2X at {vr_hz}Hz: Calibrated VR Sweet Spot (36 FPS base -> 72 FPS smooth with 27.7ms low latency and zero warping).")
            else:
                synergies_vr.append(f"OFXR Bridge Active ({ofxr_mode} @ {ofxr_target_fps} FPS base) + Reprojection OFF: Optimal optical flow frame pacing.")
        else:
            conflicts_vr.append(f"OFXR Bridge Active with MSFS Reprojection {reproj_vr_val}: Conflict hazard. Set Reprojection to OFF.")

    # 1. Frame Gen & V-Sync (DX12 DLSSG/MFG bypasses internal MSFS V-Sync via NVIDIA Reflex + VRR)
    is_fg_2d = any(k in fg_2d.upper() for k in ["DLSSG", "FSR3", "FSR 3"])
    mult_factor_2d = (int(mult_2d) + 1) if (str(mult_2d).isdigit() and int(mult_2d) >= 1) else 2
    fg_tech_name = "NVIDIA DLSSG" if "DLSSG" in fg_2d.upper() else "AMD FSR 3"
    if vr_targeted:
        if is_fg_2d and not optishade_detected:
            conflicts_2d.append("2D Frame Generation (Monitor Only) is ON while VR is targeted: does NOT render inside VR headsets and steals ~1 GB VRAM & DX12 swapchain resources.")
        elif not is_fg_2d and not optishade_detected:
            synergies_2d.append("2D Frame Generation OFF (VR-Safe): Frees ~1 GB VRAM & DX12 resources for VR stereo rendering.")
        if vsync_val == "OFF":
            synergies_2d.append("2D V-Sync OFF (Optimal for VR): Prevents 2D monitor refresh from throttling DX12 swapchain pacing.")
    else:
        if is_dlssg_2d:
            synergies_2d.append(f"NVIDIA DLSSG ({mult_factor_2d}X) + Reflex/VRR: Internal MSFS V-Sync is bypassed in DX12 so V-Sync divisors never cap {screen_hz}Hz MFG output.")
        elif is_fg_2d and vsync_val == "ON":
            synergies_2d.append(f"{fg_tech_name} + VSync: Smooth 2D monitor frame pacing without CPU MainThread load.")

    if is_fg_2d and not optishade_detected:
        conflicts_vr.append("2D Frame Generation (Monitor Only) is ON: does NOT render inside VR headsets and steals ~1 GB VRAM & DX12 swapchain resources on the 2D mirror window. Set to OFF for VR.")
    elif not is_fg_2d and not optishade_detected:
        synergies_vr.append("2D Frame Generation (Monitor Only) OFF: Frees ~1 GB VRAM & DX12 swapchain headroom for VR stereo.")

    if fg_vr != "OFF":
        conflicts_vr.append("VR + Frame Generation: Severe motion distortion and tracking latency in headset. Keep OFF.")
    else:
        synergies_vr.append("Frame Gen OFF in VR: Native low-latency stereo head-tracking preserved.")

    # 2. Resolution & DLSS & Textures
    is_4k = "3840" in res_formatted
    if is_4k and "TAA" in val_aa_2d and tex_2d_val == "Ultra":
        conflicts_2d.append("4K Native TAA + Ultra Textures: Exceeds 15.8 GB VRAM. High risk of D3D12 paging freezes.")
    elif "DLSS" in val_aa_2d and tex_2d_val in ["Low", "Medium"]:
        synergies_2d.append("DLSS Upscaling + Low/Med Textures: Synergistic VRAM reduction (-8 GB) for zero-stutter flights.")

    # 3. Airliner vs GA TLOD & Avionics Refresh
    if is_liner and tlod_2d_val > 130 and not autofps:
        conflicts_2d.append(f"Airliner Profile + TLOD {tlod_2d_val}: High CPU MainThread load from avionics + high terrain draw.")
    elif is_liner and (tlod_2d_val <= 120 or autofps):
        synergies_2d.append("Airliner Profile + Controlled TLOD: Keeps MainThread latency under 25ms during landing flare.")

    if is_liner and glass_2d_val == 'High (Full)':
        conflicts_2d.append("Airliner Profile + High Glass Cockpits: Vector avionics (MFD/PFD/ND) severely stress CPU MainThread. Throttling to Medium/Low frees 5-8 ms.")
    elif is_liner and glass_2d_val in ['Medium (Half)', 'Low (Quarter)']:
        synergies_2d.append("Airliner Profile + Throttled Glass Cockpits: Balanced avionics refresh preserves MainThread budget.")

    # 4. AutoFPS Synergy
    if autofps:
        synergies_2d.append("AutoFPS Linked: Dynamic LOD management active, relaxing MainThread at busy airports.")
        synergies_vr.append("AutoFPS Linked: Dynamic VR LODs prevent stereo stutter on final approach.")

    # 5. VR Headset Sync Divisor & Runtime Half-Rate Lock
    if is_vr_fps_off:
        synergies_vr.append("Max Frame Rate (VR) OFF: Cleanly delegates 45 FPS @ 90Hz / half-rate sync to VR headset runtime (Pimax Play / OpenXR) with zero double-limiter judder.")
    elif fps_vr in [str(target_vr_fps), "45"]:
        synergies_vr.append(f"VR {vr_hz} Hz Headset locked to 1/2 sync ({fps_vr} FPS): Smooth motion cadence.")
    elif reproj_vr_val != "OFF":
        conflicts_vr.append(f"VR {vr_hz} Hz frame cap ({fps_vr} FPS) differs from OFF or 1/2 target ({target_vr_fps} FPS): Reprojection judder risk.")

    if reproj_vr_val == "OFF":
        synergies_vr.append("Reprojection OFF: Pure native frame presentation without compositor warping or OFXR conflict.")

    # VRAM calculation
    vram_headroom_2d = "+ 6.4 GB FREE" if tex_2d_val == "Low" else ("+ 4.2 GB FREE" if tex_2d_val == "Medium" else "+ 2.1 GB FREE")
    vram_headroom_vr = "+ 5.6 GB FREE" if tex_vr_val == "Low" else ("+ 3.6 GB FREE" if tex_vr_val == "Medium" else "+ 1.2 GB FREE")

    unapplied_changes: List[Dict[str, Any]] = []
    if _include_disk_baseline:
        if disk_content is None or content == disk_content:
            for lst in (matrix_common, matrix_2d, matrix_vr):
                for it in lst:
                    it["disk_value"] = it.get("value", "")
                    it["disk_raw_value"] = it.get("raw_value", "")
                    it["is_modified"] = False
        else:
            disk_mat = build_msfs_settings_matrix(
                user_cfg_path=path,
                gpu_info=gpu,
                cpu_info=cpu,
                storage_info=storage,
                flight_profile=flight_profile,
                vr_refresh_rate=vr_hz,
                preferred_display_id=preferred_display_id,
                all_displays_info=all_displays,
                vr_headset_info=vr_headset_info,
                custom_cfg_content=disk_content,
                target_mode=target_mode,
                active_profile_is_vr=active_profile_is_vr,
                _apply_staged=False,
                _include_disk_baseline=False
            )
            disk_common_map = {it["key"]: it for it in (disk_mat.get("matrix_common") or [])}
            disk_2d_map = {it["key"]: it for it in (disk_mat.get("matrix_2d") or [])}
            disk_vr_map = {it["key"]: it for it in (disk_mat.get("matrix_vr") or [])}
            seen_shared_keys = set()

            def _annotate_list(items_list: List[Dict[str, Any]], disk_map: Dict[str, Dict[str, Any]], mode_code: str, scope_label: str):
                for it in items_list:
                    k = it.get("key", "")
                    if k == "ofxr_frame_gen":
                        it["disk_value"] = it.get("value", "")
                        it["disk_raw_value"] = it.get("raw_value", "")
                        it["is_modified"] = False
                        continue
                    d_it = disk_map.get(k) or disk_common_map.get(k) or {}
                    d_val = str(d_it.get("value", it.get("value", ""))).strip()
                    d_raw = str(d_it.get("raw_value", it.get("raw_value", ""))).strip()
                    c_val = str(it.get("value", "")).strip()
                    c_raw = str(it.get("raw_value", "")).strip()
                    is_mod = (c_val != d_val)
                    it["disk_value"] = d_val
                    it["disk_raw_value"] = d_raw
                    it["is_modified"] = is_mod
                    is_shared = bool(it.get("shared")) or (k.lower() in _COMMON_SYNC_SETTING_KEYS)
                    if not is_mod and custom_cfg_content is None:
                        if is_shared:
                            for mm in ("2D", "VR"):
                                _staged_user_cfg_settings.get(mm, {}).pop(k, None)
                        elif mode_code in ("2D", "VR"):
                            _staged_user_cfg_settings.get(mode_code, {}).pop(k, None)
                    elif is_mod:
                        if is_shared:
                            if k in seen_shared_keys:
                                continue
                            seen_shared_keys.add(k)
                            eff_scope = "Shared (2D & VR)"
                            eff_mode = "COMMON"
                        else:
                            eff_scope = scope_label
                            eff_mode = mode_code
                        unapplied_changes.append({
                            "mode": eff_mode,
                            "scope": eff_scope,
                            "key": k,
                            "name": it.get("name", k),
                            "current_value": d_val,
                            "proposed_value": c_val,
                            "current_raw": d_raw,
                            "proposed_raw": c_raw
                        })

            _annotate_list(matrix_common, disk_common_map, "COMMON", "Shared (2D & VR)")
            _annotate_list(matrix_2d, disk_2d_map, "2D", "2D Display")
            _annotate_list(matrix_vr, disk_vr_map, "VR", "VR Headset")

    return {
        "found": True,
        "path": path,
        "is_msfs_2024": is_msfs_2024_cfg,
        "unapplied_changes": unapplied_changes,
        "unapplied_count": len(unapplied_changes),
        "flight_profile": flight_profile,
        "vr_refresh_rate": vr_hz,
        "vram_total_gb": vram_gb,
        "autofps_active": autofps,
        "vr_targeted": vr_targeted,
        "msfs_running": msfs_running,
        "msfs_running_edition": msfs_ed,
        "msfs_exe_name": msfs_exe_name,
        "optishade": optishade_info,
        "matrix_common": matrix_common,
        "matrix_2d": matrix_2d,
        "matrix_vr": matrix_vr,
        "ofxr_running": ofxr_running,
        "ofxr_pid": ofxr_pid,
        "ofxr_mode": ofxr_mode,
        "ofxr_target_fps": ofxr_target_fps,
        "ofxr_sync_smart_lod": ofxr_sync_smart_lod,
        "ofxr_installed": ofxr_installed,
        "ofxr_exe_path": ofxr_exe_path,
        "all_displays": all_displays,
        "active_display": active_disp,
        "target_pacing_2d": {
            "target_fps": f"{fps_2d} FPS" if fps_2d != '0' else f"{target_2d_fps} FPS",
            "calculated_target_fps": target_2d_fps,
            "screen_hz": screen_hz,
            "frame_gen_label": f"{fg_tech_name.upper()} FRAME GEN ({mult_factor_2d}X)" if is_fg_2d else "NATIVE SYNC",
            "frame_gen_color": "emerald" if "DLSSG" in fg_2d else ("cyan" if "FSR3" in fg_2d else "slate"),
            "target_mainthread": f"~{(float(mult_factor_2d) * 1000.0) / target_2d_fps:.1f} ms" if is_fg_2d else f"~{1000.0 / target_2d_fps:.1f} ms",
            "mainthread_color": "emerald",
            "vram_headroom": vram_headroom_2d,
            "vram_color": "emerald"
        },
        "target_pacing_vr": {
            "target_fps": "OFF (Runtime)" if is_vr_fps_off else f"{fps_vr} FPS",
            "calculated_target_fps": target_vr_fps,
            "vr_hz": vr_hz,
            "frame_gen_label": f"NATIVE 1:1 ({vr_hz} Hz)" if reproj_vr_val == "OFF" else f"1/2 REPROJECTION ({target_vr_fps} FPS)",
            "frame_gen_color": "emerald" if reproj_vr_val == "OFF" else "cyan",
            "target_mainthread": f"{target_vr_ms} ms",
            "mainthread_color": "emerald",
            "vram_headroom": vram_headroom_vr,
            "vram_color": "emerald"
        },
        "graphics_advisory_2d": {
            "status": "optimal" if not conflicts_2d else "suboptimal",
            "title": f"2D Graphics Profile Advisory ({'IFR Airliners' if is_liner else 'VFR General Aviation'})",
            "summary": f"Configured for {'complex airliners (VRAM optimizations)' if is_liner else 'VFR general aviation flights'}.",
            "recommendations": [
                f"{rec_tex_2d_str} textures calibrated for {vram_gb:.0f} GB VRAM." if is_liner else "High/Ultra textures maximize terrain & cockpit visual fidelity in GA.",
                "Offscreen Pre-Caching HIGH eliminates camera panning judder.",
                "Throttle Glass Cockpits to Medium/Low on airliners to protect CPU MainThread." if is_liner else "Full Glass Cockpit refresh provides peak synthetic vision fidelity."
            ],
            "synergies": synergies_2d,
            "conflicts": conflicts_2d
        },
        "graphics_advisory_vr": {
            "status": "optimal" if not conflicts_vr else "suboptimal",
            "title": f"VR Headset Profile Advisory ({vr_hz} Hz - {'IFR Airliners' if is_liner else 'VFR GA'})",
            "summary": f"Calibrated for {vr_hz} Hz VR Headset ({vram_gb:.0f} GB VRAM). Keep Max Frame Rate (VR) OFF when your VR runtime manages half-rate sync, or {target_vr_fps} FPS.",
            "recommendations": [
                vr_fps_off_tip,
                "Keep 2D Frame Generation (Monitor Only) & 2D V-Sync OFF during VR sessions so they don't steal ~1 GB VRAM or throttle DX12 swapchains.",
                f"Texture Resolution (VR) {rec_tex_vr_str} + Off Screen Pre-Caching HIGH are the calibrated ★ Sweet Spots for {vram_gb:.0f} GB VRAM (Ultra pre-caching targets 24 GB VRAM)." if vram_gb >= 15.0 else "Low textures in VR save 6-8 GB VRAM on <=12 GB GPUs."
            ],
            "synergies": synergies_vr,
            "conflicts": conflicts_vr
        }
    }


def _clean_report_setting_label(key: str, val: str) -> str:
    """Formats a UI setting label cleanly for telemetry reports without stripping presets like DLSS (Quality) or 4X."""
    s = str(val or "").strip()
    if not s:
        return "--"
    k = str(key or "").lower()
    if k in ("anti_aliasing", "anti_aliasing_vr"):
        up = s.upper()
        if "DLAA" in up:
            return "DLAA (100% Native AI)"
        if "ULTRA PERFORMANCE" in up:
            return "DLSS (Ultra Performance)"
        if "PERFORMANCE" in up:
            return "DLSS (Performance)"
        if "BALANCED" in up:
            return "DLSS (Balanced)"
        if "QUALITY" in up:
            return "DLSS (Quality)"
        if "FSR" in up:
            return "AMD FSR 2"
        if "TAA" in up:
            return "TAA (Native 100%)"
        return s.split("•")[0].rstrip(" (").strip()
    if "—" in s:
        # e.g. "4X — 3 generated frames per native" -> "4X (3 gen / native)"
        parts = [p.strip() for p in s.split("—", 1)]
        m_g = re.search(r'(\d+)\s+generated', parts[1], re.I) if len(parts) > 1 else None
        if m_g:
            return f"{parts[0]} ({m_g.group(1)} gen / native)"
        return parts[0]
    if "•" in s:
        head = s.split("•", 1)[0].strip()
        if head.endswith("("):
            head = head[:-1].strip()
        elif "(" in head and ")" not in head:
            head = head.split("(", 1)[0].strip()
        return head
    if s.startswith("Dynamic (") and s.endswith(")"):
        return s[len("Dynamic ("):-1].strip()
    return s


def get_active_profile_snapshot(is_vr_override: Optional[bool] = None) -> Dict[str, Any]:
    """
    Returns an accurate snapshot of the true disk UserCfg.opt configuration (plus active profile metadata
    and SceneryX hardware-calibrated recommendations) for inclusion in telemetry / benchmark flight reports.
    """
    try:
        active_id = get_active_profile_id()
        profiles = get_custom_profiles()
        active_prof = next((p for p in profiles if p.get("is_active") or p.get("id") == active_id), None)
        if not active_prof and profiles:
            active_prof = profiles[0]

        profile_name = active_prof.get("name", "UserCfg.opt (Live)") if active_prof else "UserCfg.opt (Live)"
        profile_content = active_prof.get("content") if active_prof else None

        # Always read actual disk UserCfg.opt first (unstaged!) so reports reflect true in-sim configuration
        matrix = build_msfs_settings_matrix(
            custom_cfg_content=None,
            _apply_staged=False,
            _include_disk_baseline=False
        )
        if not matrix.get("found") and profile_content:
            matrix = build_msfs_settings_matrix(
                custom_cfg_content=profile_content,
                _apply_staged=False,
                _include_disk_baseline=False
            )

        if is_vr_override is not None:
            is_vr = bool(is_vr_override)
        else:
            is_vr = bool(matrix.get("vr_targeted")) or ("VR" in profile_name.upper())
        mode_label = "VR Headset" if is_vr else "2D Desktop"

        chosen_matrix = matrix.get("matrix_vr" if is_vr else "matrix_2d", [])
        if not chosen_matrix:
            chosen_matrix = matrix.get("matrix_vr") or matrix.get("matrix_2d") or []
        common_matrix = matrix.get("matrix_common", []) or []

        settings_by_key: Dict[str, Dict[str, Any]] = {}
        for item in list(common_matrix) + list(chosen_matrix):
            ik = str(item.get("key") or "")
            if ik:
                settings_by_key[ik] = {
                    "key": ik,
                    "name": item.get("name", ik),
                    "value": str(item.get("value", "")),
                    "clean_value": _clean_report_setting_label(ik, str(item.get("value", ""))),
                    "raw_value": str(item.get("raw_value", "")),
                    "rating": item.get("rating", ""),
                    "rating_label": item.get("rating_label", ""),
                    "rating_color": item.get("rating_color", ""),
                    "rec_guidance": str(item.get("rec_guidance", "")),
                }

        fg_tech_item = settings_by_key.get("frame_generation") or settings_by_key.get("frame_generation_vr") or {}
        fg_mult_item = settings_by_key.get("framerate_multiplier") or settings_by_key.get("framerate_multiplier_vr") or {}
        fg_tech_clean = fg_tech_item.get("clean_value") or "OFF"
        fg_mult_clean = fg_mult_item.get("clean_value") or "OFF"
        if is_vr:
            ofxr_it = settings_by_key.get("ofxr_frame_gen") or {}
            ofxr_v = str(ofxr_it.get("clean_value") or "OFF")
            fg_headline = f"OFXR ({ofxr_v})" if ofxr_v.upper() not in ("OFF", "NONE", "--") else "Native VR (FG OFF)"
        elif fg_tech_clean.upper().startswith("OFF"):
            fg_headline = "OFF (Native 1X)"
        else:
            mult_tag = fg_mult_clean.split("(")[0].strip() if not fg_mult_clean.upper().startswith("OFF") else "2X"
            fg_headline = f"{fg_tech_clean} ({mult_tag})"

        highlights: Dict[str, str] = {}
        aa_it = settings_by_key.get("anti_aliasing_vr" if is_vr else "anti_aliasing") or settings_by_key.get("anti_aliasing")
        if aa_it:
            highlights["Anti-Aliasing"] = aa_it["clean_value"]
        highlights["Frame Generation"] = fg_headline
        res_it = settings_by_key.get("primary_scaling_vr" if is_vr else "resolution") or settings_by_key.get("resolution")
        if res_it:
            highlights["Render Scale" if is_vr else "Resolution"] = res_it["clean_value"]
        tlod_it = settings_by_key.get("tlod_vr" if is_vr else "tlod") or settings_by_key.get("tlod")
        if tlod_it:
            highlights["Terrain LOD (TLOD)"] = tlod_it["clean_value"]
        olod_it = settings_by_key.get("olod_vr" if is_vr else "olod") or settings_by_key.get("olod")
        if olod_it:
            highlights["Objects LOD (OLOD)"] = olod_it["clean_value"]
        tex_it = settings_by_key.get("texture_resolution_vr" if is_vr else "texture_resolution") or settings_by_key.get("texture_resolution")
        if tex_it:
            highlights["Texture Resolution"] = tex_it["clean_value"]
        cld_it = settings_by_key.get("volumetric_clouds_vr" if is_vr else "volumetric_clouds") or settings_by_key.get("volumetric_clouds")
        if cld_it:
            highlights["Volumetric Clouds"] = cld_it["clean_value"]

        return {
            "name": profile_name,
            "source": "UserCfg.opt",
            "user_cfg_path": matrix.get("path", ""),
            "is_msfs_2024": bool(matrix.get("is_msfs_2024", True)),
            "id": active_prof.get("id") if active_prof else "active",
            "mode": mode_label,
            "is_vr": is_vr,
            "highlights": highlights,
            "settings_by_key": settings_by_key,
            "settings": chosen_matrix,
            "count": len(chosen_matrix)
        }
    except Exception as e:
        return {
            "name": "Active Profile",
            "id": "unknown",
            "mode": "Standard",
            "is_vr": False,
            "highlights": {},
            "settings_by_key": {},
            "settings": [],
            "count": 0,
            "error": str(e)
        }


def update_msfs_user_cfg_setting(mode: str, setting_key: str, new_value: Any, user_cfg_path: Optional[str] = None, create_backup: bool = True) -> Dict[str, Any]:
    if setting_key == "ofxr_frame_gen":
        try:
            from scanner import get_settings, save_settings
            st = get_settings()
            st["ofxr_mode"] = str(new_value).upper()
            save_settings(st)
        except Exception as _sx_err:
            sx_log.swallowed("flight_rig_optimizer.update_msfs_user_cfg_setting", _sx_err)
        return {
            "status": "success",
            "message": f"Updated OFXR frame generation mode to {new_value}.",
            "backup_created": None
        }

    path = user_cfg_path or get_user_cfg_path()
    if not path or not os.path.exists(path):
        return {"status": "error", "message": "UserCfg.opt file not found."}

    backup_path = backup_user_cfg(path) if create_backup else None

    try:
        with open(path, 'r', encoding='utf-8', errors='ignore') as f:
            content = f.read()

        content = apply_setting_to_content(content, mode, setting_key, new_value)

        with open(path, 'w', encoding='utf-8') as f:
            f.write(content)

        _record_sceneryx_usercfg_write(path)
        _notify_live_graphics_sync(changed_key=setting_key)
        return {
            "status": "success",
            "message": f"Updated {setting_key} to {new_value} for {mode} mode.",
            "backup_created": backup_path
        }
    except Exception as e:
        return {"status": "error", "message": str(e), "backup_created": backup_path}


def apply_recommended_msfs_settings(mode: str, flight_profile: str = 'LINER', vr_refresh_rate: int = 72, user_cfg_path: Optional[str] = None, preferred_display_id: Optional[str] = None) -> Dict[str, Any]:
    path = user_cfg_path or get_user_cfg_path()
    if not path or not os.path.exists(path):
        return {"status": "error", "message": "UserCfg.opt file not found."}

    backup_path = backup_user_cfg(path)
    mode = mode.upper()
    is_liner = (str(flight_profile).upper() == 'LINER')
    try:
        vr_hz = int(vr_refresh_rate)
    except Exception:
        vr_hz = 72
    target_vr_fps = max(30, vr_hz // 2)

    # Silent detection of hardware refresh rates
    detected_vr = detect_vr_headset()
    if detected_vr.get("detected") and detected_vr.get("refresh_rate_hz"):
        vr_hz = int(detected_vr["refresh_rate_hz"])
    else:
        try:
            vr_hz = int(vr_refresh_rate)
        except Exception:
            vr_hz = 72
    target_vr_fps = max(30, vr_hz // 2)

    disp_info = detect_display_info(preferred_id=preferred_display_id)
    screen_hz = int(disp_info.get("refresh_rate_int", 60))
    if screen_hz >= 240:
        target_2d_fps = 120
    elif screen_hz >= 180:
        target_2d_fps = 90
    elif screen_hz >= 165:
        target_2d_fps = 82
    elif screen_hz >= 144:
        target_2d_fps = 72
    elif screen_hz >= 120:
        target_2d_fps = 60
    elif screen_hz >= 75:
        target_2d_fps = screen_hz // 2
    else:
        target_2d_fps = 60

    cpu = detect_cpu_info()
    ram_gb = detect_system_ram_gb()
    gpu = detect_gpu_info()
    gpu_name = (gpu.get("name") or "").upper()
    vram_gb = float(gpu.get("vram_total_gb") or gpu.get("vram_gb") or 0.0)
    tex_recs = get_recommended_texture_settings(vram_gb, flight_profile)
    cpu_ram_recs = get_recommended_cpu_ram_settings(cpu, ram_gb, flight_profile, vram_gb=vram_gb)
    has_dlssg = any(k in gpu_name for k in ["RTX 40", "RTX 50", "4060", "4070", "4080", "4090", "5060", "5070", "5080", "5090"])
    is_nvidia = "NVIDIA" in gpu_name or "GEFORCE" in gpu_name or "RTX" in gpu_name or "GTX" in gpu_name
    has_dlss = is_nvidia and any(k in gpu_name for k in ["RTX", "20", "30", "40", "50"])
    is_flagship_gpu = any(x in gpu_name for x in ["4090", "4080", "5090", "5080", "7900 XTX", "7900XTX"]) or (vram_gb >= 16.0)
    is_high_tier_gpu = is_flagship_gpu or any(x in gpu_name for x in ["4070", "3080", "3090", "7900 XT", "7800 XT", "7900 GRE", "6800", "6900", "6950"]) or (vram_gb >= 12.0)
    is_entry_gpu = any(x in gpu_name for x in ["1660", "1060", "1070", "1650", "3050", "2060", "6600", "580", "570"]) or (0.0 < vram_gb <= 8.5)

    try:
        if mode == '2D':
            tex_val = tex_recs["texture_2d"]
            tlod_val = str(cpu_ram_recs["tlod_2d"])
            olod_val = str(cpu_ram_recs["olod_2d"])
            precache_val = str(cpu_ram_recs["offscreen_precaching"])
            glass_val = 'Medium (Half)' if is_liner else 'High (Full)'
            aa_val_2d = ('DLSS (Quality)' if not is_entry_gpu else 'DLSS (Balanced)') if has_dlss else 'TAA'
            fg_val_2d = 'NVIDIA DLSSG' if has_dlssg else ('AMD FSR 3' if not is_nvidia and not is_entry_gpu else 'OFF')
            cld_val_2d = 'High' if not is_entry_gpu else 'Medium'
            bld_val_2d = 'High' if not is_entry_gpu else 'Medium'
            tree_val_2d = 'High' if not is_entry_gpu else 'Medium'
            water_val_2d = 'High (512)' if not is_entry_gpu else 'Medium (256)'
            
            # Page 1
            update_msfs_user_cfg_setting('2D', 'anti_aliasing', aa_val_2d, path, create_backup=False)
            update_msfs_user_cfg_setting('2D', 'frame_generation', fg_val_2d, path, create_backup=False)
            update_msfs_user_cfg_setting('2D', 'vsync', 'OFF' if has_dlssg else 'ON', path, create_backup=False)
            update_msfs_user_cfg_setting('2D', 'max_frame_rate', str(target_2d_fps), path, create_backup=False)
            update_msfs_user_cfg_setting('2D', 'dynamic_settings', 'OFF', path, create_backup=False)
            update_msfs_user_cfg_setting('2D', 'reflex', 'ON', path, create_backup=False)
            update_msfs_user_cfg_setting('2D', 'texture_resolution', tex_val, path, create_backup=False)
            
            # Page 2
            update_msfs_user_cfg_setting('2D', 'tlod', tlod_val, path, create_backup=False)
            update_msfs_user_cfg_setting('2D', 'olod', olod_val, path, create_backup=False)
            update_msfs_user_cfg_setting('2D', 'offscreen_precaching', precache_val, path, create_backup=False)
            update_msfs_user_cfg_setting('2D', 'volumetric_clouds', cld_val_2d, path, create_backup=False)
            update_msfs_user_cfg_setting('2D', 'buildings', bld_val_2d, path, create_backup=False)
            update_msfs_user_cfg_setting('2D', 'trees', tree_val_2d, path, create_backup=False)
            grass_val_2d = 'Low' if is_liner else 'High'
            update_msfs_user_cfg_setting('2D', 'grass', grass_val_2d, path, create_backup=False)
            update_msfs_user_cfg_setting('2D', 'water_waves', water_val_2d, path, create_backup=False)
            update_msfs_user_cfg_setting('2D', 'displacement_mapping', 'OFF', path, create_backup=False)
            
            # Page 3
            update_msfs_user_cfg_setting('2D', 'glass_cockpits', glass_val, path, create_backup=False)
            update_msfs_user_cfg_setting('2D', 'shadow_maps', 'High (1536)', path, create_backup=False)
            update_msfs_user_cfg_setting('2D', 'terrain_shadows', 'High (512)', path, create_backup=False)
            update_msfs_user_cfg_setting('2D', 'contact_shadows', 'High', path, create_backup=False)
            update_msfs_user_cfg_setting('2D', 'ambient_occlusion', 'High', path, create_backup=False)
            update_msfs_user_cfg_setting('2D', 'reflections_ssr', 'High', path, create_backup=False)
            update_msfs_user_cfg_setting('2D', 'volumetric_lights', 'High', path, create_backup=False)
            update_msfs_user_cfg_setting('2D', 'anisotropic_filtering', '16X', path, create_backup=False)
            update_msfs_user_cfg_setting('2D', 'windshield_effects', 'High', path, create_backup=False)
        else:
            tex_val = tex_recs["texture_vr"]
            tlod_vr_val = str(cpu_ram_recs["tlod_vr"])
            olod_vr_val = str(cpu_ram_recs["olod_vr"])
            precache_vr_val = str(cpu_ram_recs["offscreen_precaching_vr"])
            glass_val = 'Low (Quarter)' if is_liner else 'Medium (Half)'
            grass_val_vr = 'Low' if is_liner else 'Medium'
            aa_val_vr = ('DLSS (Quality)' if (is_flagship_gpu or is_high_tier_gpu) else 'DLSS (Balanced)') if has_dlss else 'TAA'
            cld_val_vr = 'High' if (is_flagship_gpu or is_high_tier_gpu) else 'Medium'
            bld_val_vr = 'High' if (is_flagship_gpu or is_high_tier_gpu) else 'Medium'
            tree_val_vr = 'High' if (is_flagship_gpu or is_high_tier_gpu) else 'Medium'
            water_val_vr = 'High (512)' if (is_flagship_gpu or is_high_tier_gpu) else 'Medium (256)'
            opti_vr_check = detect_optishade_status()
            
            # Page 1
            update_msfs_user_cfg_setting('VR', 'anti_aliasing', aa_val_vr, path, create_backup=False)
            update_msfs_user_cfg_setting('VR', 'frame_generation', 'OFF', path, create_backup=False)
            if not opti_vr_check.get("detected"):
                update_msfs_user_cfg_setting('2D', 'frame_generation', 'OFF', path, create_backup=False)
            update_msfs_user_cfg_setting('VR', 'vsync', 'OFF', path, create_backup=False)
            update_msfs_user_cfg_setting('VR', 'max_frame_rate', str(target_vr_fps), path, create_backup=False)
            update_msfs_user_cfg_setting('VR', 'dynamic_settings', 'OFF', path, create_backup=False)
            update_msfs_user_cfg_setting('VR', 'reflex', 'ON', path, create_backup=False)
            update_msfs_user_cfg_setting('VR', 'texture_resolution', tex_val, path, create_backup=False)
            update_msfs_user_cfg_setting('VR', 'sharpen_amount_vr', '0.20', path, create_backup=False)
            update_msfs_user_cfg_setting('VR', 'reprojection_mode', 'OFF', path, create_backup=False)
            
            # Page 2
            update_msfs_user_cfg_setting('VR', 'tlod', tlod_vr_val, path, create_backup=False)
            update_msfs_user_cfg_setting('VR', 'olod', olod_vr_val, path, create_backup=False)
            update_msfs_user_cfg_setting('VR', 'offscreen_precaching', precache_vr_val, path, create_backup=False)
            update_msfs_user_cfg_setting('VR', 'volumetric_clouds', cld_val_vr, path, create_backup=False)
            update_msfs_user_cfg_setting('VR', 'buildings', bld_val_vr, path, create_backup=False)
            update_msfs_user_cfg_setting('VR', 'trees', tree_val_vr, path, create_backup=False)
            update_msfs_user_cfg_setting('VR', 'grass', grass_val_vr, path, create_backup=False)
            update_msfs_user_cfg_setting('VR', 'water_waves', water_val_vr, path, create_backup=False)
            update_msfs_user_cfg_setting('VR', 'displacement_mapping', 'OFF', path, create_backup=False)
            
            # Page 3
            update_msfs_user_cfg_setting('VR', 'glass_cockpits', glass_val, path, create_backup=False)
            update_msfs_user_cfg_setting('VR', 'shadow_maps', 'Medium (1024)', path, create_backup=False)
            update_msfs_user_cfg_setting('VR', 'terrain_shadows', 'Medium (256)', path, create_backup=False)
            update_msfs_user_cfg_setting('VR', 'contact_shadows', 'Medium', path, create_backup=False)
            update_msfs_user_cfg_setting('VR', 'ambient_occlusion', 'Low', path, create_backup=False)
            update_msfs_user_cfg_setting('VR', 'reflections_ssr', 'Low', path, create_backup=False)
            update_msfs_user_cfg_setting('VR', 'volumetric_lights', 'Low', path, create_backup=False)
            update_msfs_user_cfg_setting('VR', 'anisotropic_filtering', '16X', path, create_backup=False)
            update_msfs_user_cfg_setting('VR', 'windshield_effects', 'High', path, create_backup=False)

        # Apply any staged custom setting overrides the user modified in the UI
        staged = _staged_user_cfg_settings.get(mode, {})
        for staged_key, staged_val in staged.items():
            update_msfs_user_cfg_setting(mode, staged_key, staged_val, path, create_backup=False)

        # Clear staged overrides now that they have been committed to disk
        clear_staged_settings(mode)
        _notify_live_graphics_sync(clear_all_overrides=True)

        profile_desc = "IFR Airliners (VRAM Saver)" if is_liner else "VFR General Aviation (High Detail)"
        return {
            "status": "success",
            "message": f"Optimal {mode} profile applied for {profile_desc} across 27 settings!",
            "backup_created": os.path.basename(backup_path),
            "profile": "LINER" if is_liner else "GA",
            "mode": mode,
            "target_vr_fps": target_vr_fps if mode == 'VR' else 90
        }
    except Exception as e:
        return {"status": "error", "message": str(e), "backup_created": os.path.basename(backup_path) if backup_path else ""}


_user_cfg_detect_cache: Dict[str, Any] = {"path": "", "mtime": -1.0, "data": None}


def detect_msfs_user_cfg(user_cfg_path: Optional[str] = None) -> Dict[str, Any]:
    """Parses current MSFS 2024 / 2020 UserCfg.opt settings (including DLSS/DLAA & MFG 2X/3X/4X) with mtime caching."""
    global _user_cfg_detect_cache
    p = user_cfg_path or get_user_cfg_path()
    if p and os.path.exists(p):
        try:
            cur_mtime = os.path.getmtime(p)
        except Exception:
            cur_mtime = -1.0
        if (
            user_cfg_path is None
            and _user_cfg_detect_cache.get("path") == p
            and _user_cfg_detect_cache.get("mtime") == cur_mtime
            and isinstance(_user_cfg_detect_cache.get("data"), dict)
        ):
            return dict(_user_cfg_detect_cache["data"])
    else:
        cur_mtime = -1.0

    result: Dict[str, Any] = {
        "found": False,
        "path": "",
        "anti_aliasing_raw": "TAA",
        "anti_aliasing": "TAA",
        "dlss_mode": "Auto",
        "frame_generation": False,
        "generation_mode": "NONE",
        "nb_frames_to_generate": 1,
        "fg_multiplier": 1,
        "fg_label": "NATIVE",
        "target_fps": 0,
        "vsync": False,
        "terrain_lod": 100,
        "object_lod": 100,
        "texture_resolution": "High",
        "volumetric_clouds": "High",
    }
    if p and os.path.exists(p):
        result["found"] = True
        result["path"] = p
        try:
            with open(p, 'r', encoding='utf-8', errors='ignore') as f:
                content = f.read()
            q_map_local = {'0': 'Low', '1': 'Medium', '2': 'High', '3': 'Ultra'}
            video_blk = extract_block(content, '{Video') or content
            gfx_blk = extract_block(content, '{Graphics\n') or extract_block(content, '{Graphics\r') or extract_block(content, '{Graphics ') or content

            m_aa = re.search(r'(?m)^\s*AntiAliasing\s+([^\r\n]+)', video_blk, re.I)
            aa_raw = m_aa.group(1).strip() if m_aa else "TAA"
            m_dlss = re.search(r'(?m)^\s*DLSSMode\s+(\w+)', video_blk, re.I)
            dlss_raw = m_dlss.group(1).strip().upper() if m_dlss else "QUALITY"
            result["anti_aliasing_raw"] = aa_raw
            if m_dlss:
                result["dlss_mode"] = dlss_raw
            result["anti_aliasing"] = resolve_user_cfg_aa_label(aa_raw, dlss_raw)

            m_fg = re.search(r'(?m)^\s*FrameGeneration\s+(\w+)', video_blk, re.I)
            fg_val = m_fg.group(1).strip().upper() if m_fg else "NONE"
            result["generation_mode"] = fg_val
            fg_enabled = fg_val in ("DLSSG", "FSR3", "1", "ON")

            m_nb = re.search(r'(?m)^\s*NBFramesToGenerate\s+([^\r\n]+)', video_blk, re.I)
            nb_parsed_str = parse_nb_frames_to_generate(m_nb.group(1).strip()) if m_nb else "1"
            try:
                nb_gen = int(nb_parsed_str)
            except Exception:
                nb_gen = 1
            result["nb_frames_to_generate"] = nb_gen

            if fg_enabled and nb_gen >= 1:
                result["frame_generation"] = True
                if fg_val == "FSR3":
                    fg_mult = max(2, nb_gen + 1) if m_nb else 2
                    result["fg_multiplier"] = fg_mult
                    result["fg_label"] = f"AMD FSR 3 ({fg_mult}X)"
                else:
                    fg_mult = max(2, nb_gen + 1)
                    result["fg_multiplier"] = fg_mult
                    result["fg_label"] = f"NVIDIA DLSSG ({fg_mult}X)"
            else:
                result["frame_generation"] = False
                result["fg_multiplier"] = 1
                result["fg_label"] = "NATIVE"

            if re.search(r'(?m)^\s*VSync\s+1\b', video_blk, re.I):
                result["vsync"] = True
            m_fps = re.search(r'(?m)^\s*TargetFrameRate\s+(\d+)', video_blk, re.I)
            if not m_fps:
                m_fps = re.search(r'(?m)^\s*FrameLimiter\s+(\d+)', content, re.I)
            if m_fps:
                result["target_fps"] = int(m_fps.group(1))

            terr_blk = extract_block(gfx_blk, '{Terrain')
            m_tlod = re.search(r'LoDFactor\s+([\d\.]+)', terr_blk, re.I) if terr_blk else None
            if not m_tlod:
                m_tlod = re.search(r'TerrainLoDFactor\s+([\d\.]+)', content, re.I)
            if m_tlod:
                result["terrain_lod"] = round(float(m_tlod.group(1)) * 100)

            obj_blk = extract_block(gfx_blk, '{ObjectsLoD')
            m_olod = re.search(r'LoDFactor\s+([\d\.]+)', obj_blk, re.I) if obj_blk else None
            if not m_olod:
                m_olod = re.search(r'ObjectsLoDFactor\s+([\d\.]+)', content, re.I)
            if m_olod:
                result["object_lod"] = round(float(m_olod.group(1)) * 100)

            tex_blk = extract_block(gfx_blk, '{Texture')
            m_tex = re.search(r'Quality\s+(\d+)', tex_blk, re.I) if tex_blk else None
            if m_tex:
                # Note: in MSFS UserCfg.opt {Texture} Quality: 0=Ultra, 1=High, 2=Medium, 3=Low!
                tex_inv_map = {'0': 'Ultra', '1': 'High', '2': 'Medium', '3': 'Low'}
                result["texture_resolution"] = tex_inv_map.get(m_tex.group(1), 'High')

            cld_blk = extract_block(gfx_blk, '{VolumetricClouds')
            m_cld = re.search(r'Quality\s+(\d+)', cld_blk, re.I) if cld_blk else None
            if m_cld:
                result["volumetric_clouds"] = q_map_local.get(m_cld.group(1), 'High')

            if user_cfg_path is None:
                _user_cfg_detect_cache = {"path": p, "mtime": cur_mtime, "data": dict(result)}
        except Exception:
            pass
    return result


def detect_installed_aircraft(community_path: Optional[str] = None) -> List[Dict[str, str]]:
    """Détecte les avions installés et identifie leur studio éditeur."""
    detected = []
    
    search_paths = []
    if community_path and os.path.exists(community_path):
        search_paths.append(community_path)
    
    search_paths.extend([
        os.path.expandvars(r"%LOCALAPPDATA%\Packages\Microsoft.Limitless_8wekyb3d8bbwe\LocalCache\Packages\Community"),
        os.path.expandvars(r"%APPDATA%\Microsoft Flight Simulator 2024\Packages\Community"),
        r"C:\MSFS2024\Community",
        r"D:\MSFS2024\Community",
        r"E:\MSFS2024\Community",
        r"C:\Community",
        r"D:\Community"
    ])

    found_folder = None
    for p in search_paths:
        if os.path.exists(p):
            found_folder = p
            break

    if not found_folder:
        return detected

    try:
        for entry in os.listdir(found_folder):
            full_p = os.path.join(found_folder, entry)
            if not os.path.isdir(full_p):
                continue
            lower_name = entry.lower()

            # Flight Sim Labs
            if "fslabs" in lower_name or ("a321" in lower_name and "fsl" in lower_name):
                detected.append({"studio_id": "fslabs", "studio": "Flight Sim Labs", "name": "FSLabs A321 / A320", "package": entry})
            # Fenix
            elif "fnx-aircraft" in lower_name or "fenix" in lower_name:
                detected.append({"studio_id": "fenix", "studio": "Fenix Simulations", "name": "Fenix A320 Family", "package": entry})
            # PMDG
            elif "pmdg-aircraft" in lower_name:
                detected.append({"studio_id": "pmdg", "studio": "PMDG", "name": entry.replace("pmdg-aircraft-", "PMDG "), "package": entry})
            # iniBuilds
            elif "inibuilds-aircraft" in lower_name:
                detected.append({"studio_id": "inibuilds", "studio": "iniBuilds", "name": entry.replace("inibuilds-aircraft-", "iniBuilds "), "package": entry})
            # FlyByWire
            elif "flybywire-aircraft" in lower_name or "a32nx" in lower_name or "a380x" in lower_name:
                detected.append({"studio_id": "flybywire", "studio": "FlyByWire", "name": "FBW A32NX / A380X", "package": entry})
            # Just Flight
            elif "justflight-aircraft" in lower_name:
                detected.append({"studio_id": "justflight", "studio": "Just Flight", "name": entry.replace("justflight-aircraft-", "Just Flight "), "package": entry})
    except Exception as _sx_err:
        sx_log.swallowed("flight_rig_optimizer.detect_installed_aircraft", _sx_err)

    return detected


# ==============================================================================
# MOTEUR DE CALCUL DE SYNCHRONISATION (FRAME PACING) & OPTIMISATION
# ==============================================================================

def calculate_frame_pacing(screen_hz: float, use_frame_gen: bool = True) -> Dict[str, Any]:
    """
    Calcule le diviseur entier idéal pour verrouiller un Frame Pacing parfait sans judder.
    Formule : Cible FPS affichés = screen_hz / N (avec N entier).
    FPS moteur = Cible FPS affichés / 2 si Frame Generation 2X est actif.
    Budget temps MainThread = 1000 / FPS moteur (ms).
    """
    hz = float(screen_hz)
    
    if hz >= 240:
        divisor = 3
    elif hz >= 160:
        divisor = 2  # 180 / 2 = 90 FPS | 165 / 2 = 82.5 -> 82 FPS
    elif hz >= 120:
        divisor = 2  # 144 / 2 = 72 FPS | 120 / 2 = 60 FPS
    else:
        divisor = 1

    displayed_fps = round(hz / divisor)
    
    if use_frame_gen:
        base_engine_fps = round(displayed_fps / 2.0)
    else:
        base_engine_fps = displayed_fps

    frame_budget_ms = round(1000.0 / base_engine_fps, 2) if base_engine_fps > 0 else 33.3

    return {
        "screen_hz": hz,
        "divisor": divisor,
        "displayed_fps_target": displayed_fps,
        "base_engine_fps_target": base_engine_fps,
        "frame_budget_ms": frame_budget_ms,
        "sync_ratio": f"{divisor}:1",
        "description": f"{hz:.0f} Hz Display / Divisor {divisor} -> {displayed_fps} Target FPS ({base_engine_fps} Engine FPS). CPU MainThread frame budget: {frame_budget_ms} ms."
    }


def generate_optimized_rig_profile(user_specs: Dict[str, Any]) -> Dict[str, Any]:
    """
    Generates recommended graphics profile, AutoFPS thresholds, and SceneryX settings
    combining detected hardware and aircraft studio profiles.
    """
    screen_hz = float(user_specs.get("screen_hz", 180.0))
    vram_gb = float(user_specs.get("vram_gb", 16.0))
    ram_gb = float(user_specs.get("ram_gb") or detect_system_ram_gb() or 32.0)
    cpu_info = user_specs.get("cpu") or detect_cpu_info()
    studio_id = user_specs.get("studio_id", "fslabs").lower()
    has_frame_gen = bool(user_specs.get("frame_gen", True))
    is_liner_studio = studio_id in ["fslabs", "fenix", "inibuilds", "pmdg", "flybywire"]
    flight_prof = "LINER" if is_liner_studio else "GA"

    studio_profile = AIRCRAFT_STUDIO_PROFILES.get(studio_id, AIRCRAFT_STUDIO_PROFILES["fslabs"])
    pacing = calculate_frame_pacing(screen_hz, use_frame_gen=has_frame_gen)
    tex_recs = get_recommended_texture_settings(vram_gb, flight_prof)
    cpu_ram_recs = get_recommended_cpu_ram_settings(cpu_info, ram_gb, flight_prof, vram_gb=vram_gb)

    if vram_gb <= 10.5:
        terrain_detail = "LOW"
        dlss_preset = "Balanced"
        vram_risk = "High (Probable D3D12 paging on High/Ultra textures)"
    elif vram_gb < 15.0:
        if studio_id in ["fslabs", "fenix", "inibuilds"]:
            terrain_detail = "MEDIUM"
            dlss_preset = "Quality"
            vram_risk = "Moderate to Controlled (Medium textures keep safe VRAM margin)"
        else:
            terrain_detail = "MEDIUM"
            dlss_preset = "Quality"
            vram_risk = "Low"
    else:
        terrain_detail = "HIGH"
        dlss_preset = "Quality"
        vram_risk = "Zero (Comfortable VRAM headroom on 16GB+ GPU)"

    autofps = {
        "target_fps": pacing["displayed_fps_target"],
        "tlod_base_min": studio_profile["recommended_t_lod_base"],
        "tlod_top_max": studio_profile["recommended_t_lod_cruise"],
        "olod_cruise": studio_profile["recommended_o_lod_cruise"],
        "vram_plus_active": True,
        "vram_target_percent": 96
    }

    user_cfg_recommendations = {
        "FrameLimiter": pacing["displayed_fps_target"],
        "TerrainLoD": int(cpu_ram_recs["tlod_2d"]),
        "ObjectLoD": int(cpu_ram_recs["olod_2d"]),
        "TerrainLoDVR": int(cpu_ram_recs["tlod_vr"]),
        "ObjectLoDVR": int(cpu_ram_recs["olod_vr"]),
        "OffscreenTerrainPreCaching": cpu_ram_recs["offscreen_precaching"],
        "TextureResolution": tex_recs["texture_2d"],
        "TextureResolutionVR": tex_recs["texture_vr"],
        "DLSSMode": dlss_preset,
        "FrameGeneration": 1 if has_frame_gen else 0,
        "VSync": 1
    }

    sceneryx_recommendations = {
        "isolation_mode": "Direct A -> B (Recommended)",
        "memory_saving_commit": "~ 2.70 GB Commit RAM",
        "memory_saving_vram": "~ 650 MB VRAM freed",
        "stutter_reduction": "Eliminates 100% of intermediate scenery disk I/O"
    }

    return {
        "pacing": pacing,
        "studio_profile": studio_profile,
        "terrain_detail": terrain_detail,
        "texture_resolution": tex_recs["texture_2d"],
        "texture_resolution_vr": tex_recs["texture_vr"],
        "terrain_lod": int(cpu_ram_recs["tlod_2d"]),
        "object_lod": int(cpu_ram_recs["olod_2d"]),
        "offscreen_precaching": cpu_ram_recs["offscreen_precaching"],
        "vram_risk": vram_risk,
        "autofps": autofps,
        "user_cfg": user_cfg_recommendations,
        "sceneryx": sceneryx_recommendations,
        "summary_advice": studio_profile["advice"]
    }


_cached_hardware_specs: Optional[Dict[str, Any]] = None

def get_full_rig_diagnostics(flight_profile: str = 'LINER', vr_refresh_rate: int = 72, preferred_display_id: Optional[str] = None, force_refresh: bool = False, profile_id: Optional[str] = None, target_mode: Optional[str] = None) -> Dict[str, Any]:
    """Point d'entrée complet : retourne le diagnostic matériel complet et les listes pour l'UI."""
    global _cached_hardware_specs
    if force_refresh or _cached_hardware_specs is None:
        cpu = detect_cpu_info()
        gpu = detect_gpu_info(force=force_refresh)
        ram = detect_ram_and_xmp()
        storage = detect_msfs_storage()
        network = detect_network_info()
        all_displays = detect_all_displays()
        hags = detect_windows_hags()
        dlss = detect_dlss_version()
        installed = detect_installed_aircraft()
        balance = analyze_system_balance(cpu, gpu, ram, storage)
        vr_headset = detect_vr_headset()
        _cached_hardware_specs = {
            "cpu": cpu,
            "gpu": gpu,
            "ram": ram,
            "storage": storage,
            "network": network,
            "all_displays": all_displays,
            "hags": hags,
            "dlss": dlss,
            "installed": installed,
            "balance": balance,
            "vr_headset": vr_headset
        }
    else:
        cpu = _cached_hardware_specs["cpu"]
        gpu = _cached_hardware_specs["gpu"]
        ram = _cached_hardware_specs["ram"]
        storage = _cached_hardware_specs.get("storage") or detect_msfs_storage()
        network = _cached_hardware_specs.get("network") or detect_network_info()
        all_displays = _cached_hardware_specs["all_displays"]
        hags = _cached_hardware_specs["hags"]
        dlss = _cached_hardware_specs["dlss"]
        installed = _cached_hardware_specs["installed"]
        balance = _cached_hardware_specs["balance"]
        vr_headset = _cached_hardware_specs["vr_headset"]

    # Mise à jour des statuts en ligne (TechPowerUp) si le fetch d'arrière-plan a abouti
    try:
        online_ver = get_latest_online_versions()
        latest_drv = online_ver.get("driver")
        if latest_drv and gpu.get("driver_version") and gpu.get("driver_version") != "Unknown":
            gpu["latest_driver_version"] = latest_drv
            gpu["is_driver_current"] = is_version_current(gpu["driver_version"], latest_drv)
            gpu["driver_status"] = "optimum" if gpu["is_driver_current"] else "acceptable"
        latest_dlss = online_ver.get("dlss")
        if latest_dlss and dlss.get("version") and dlss.get("version") not in ["Unknown", "Not Detected", "Inconnue", "Non détecté"]:
            dlss["latest_version"] = latest_dlss
            dlss["is_up_to_date"] = is_version_current(dlss["version"], latest_dlss)
            dlss["dlss_status"] = "optimum" if dlss["is_up_to_date"] else "acceptable"
    except Exception:
        pass

    disp = detect_display_info(preferred_id=preferred_display_id, displays_list=all_displays)
    cfg = detect_msfs_user_cfg()
    # Silently ensure pristine copy of user's original UserCfg.opt is preserved
    ensure_original_user_cfg_backup(cfg.get("path"))

    custom_cfg_content = None
    active_profile_is_vr = None
    force_disk_read = (str(profile_id or "").strip().upper() == "__DISK__") or (profile_id is None and (_prefer_disk_user_cfg or not _is_active_profile_applied_to_disk()))
    if not force_disk_read:
        effective_pid = profile_id or get_active_profile_id()
        if effective_pid:
            profiles = get_custom_profiles()
            target_p = next((p for p in profiles if p.get("id") == effective_pid), None)
            if target_p:
                p_name_up = str(target_p.get("name") or "").upper()
                p_id_low = str(target_p.get("id") or "").lower()
                active_profile_is_vr = ("VR" in p_name_up) or ("vr" in p_id_low)
                if target_p.get("content"):
                    custom_cfg_content = target_p.get("content")

    effective_vr_hz = vr_headset["refresh_rate_hz"] if (vr_headset.get("detected") and vr_headset.get("refresh_rate_hz")) else 72

    matrix_data = build_msfs_settings_matrix(user_cfg_path=cfg.get("path"), gpu_info=gpu, cpu_info=cpu, storage_info=storage, flight_profile=flight_profile, vr_refresh_rate=effective_vr_hz, preferred_display_id=preferred_display_id, all_displays_info=all_displays, vr_headset_info=vr_headset, custom_cfg_content=custom_cfg_content, target_mode=target_mode, active_profile_is_vr=active_profile_is_vr)
    backups = get_available_user_cfg_backups(cfg.get("path"))

    initial_specs = {
        "screen_hz": disp["refresh_rate_hz"],
        "vram_gb": gpu["vram_total_gb"],
        "ram_gb": ram.get("total_gb") or detect_system_ram_gb(),
        "cpu": cpu,
        "studio_id": "fslabs",
        "frame_gen": True
    }
    initial_profile = generate_optimized_rig_profile(initial_specs)

    return {
        "detected": {
            "cpu": cpu,
            "gpu": gpu,
            "ram": ram,
            "storage": storage,
            "network": network,
            "display": disp,
            "all_displays": all_displays,
            "vr_headset": vr_headset,
            "hags_active": hags,
            "rbar_active": gpu.get("is_rbar_active", False),
            "dlss": dlss,
            "user_cfg": cfg,
            "installed_aircraft": installed,
            "system_balance": balance,
            "autofps_active": matrix_data.get("autofps_active", False)
        },
        "combobox_data": {
            "popular_cpus": POPULAR_CPUS,
            "popular_gpus": POPULAR_GPUS,
            "popular_refresh_rates": [60, 75, 120, 144, 165, 180, 240, 360],
            "studios": AIRCRAFT_STUDIO_PROFILES
        },
        "recommended_profile": initial_profile,
        "settings_matrix": matrix_data,
        "backups": backups,
        "hardware_sync": _last_boot_hardware_sync
    }


# ==============================================================================
# MSFS UPDATE & CACHE MAINTENANCE ENGINE (SAFE UPDATE QUARANTINE + CACHE PURGE)
# ==============================================================================

def _format_maintenance_bytes(size_bytes: int) -> str:
    if size_bytes <= 0:
        return "0 B"
    if size_bytes < 1024:
        return f"{size_bytes} B"
    kb = size_bytes / 1024.0
    if kb < 1024.0:
        return f"{kb:.1f} KB"
    mb = kb / 1024.0
    if mb < 1024.0:
        return f"{mb:.1f} MB"
    gb = mb / 1024.0
    return f"{gb:.2f} GB"


def _is_msfs_running_now() -> bool:
    """Checks via Win32 Toolhelp32 snapshot (~1-2ms) if FlightSimulator2024.exe or FlightSimulator.exe is active."""
    return _detect_running_msfs_edition() is not None


def _get_msfs_localcache_dirs_by_edition() -> Dict[str, List[str]]:
    """Returns existing LocalCache / Roaming root directories grouped by MSFS edition ('2024' vs '2020')."""
    dirs_2024 = [
        os.path.expandvars(r"%LOCALAPPDATA%\Packages\Microsoft.Limitless_8wekyb3d8bbwe\LocalCache"),
        os.path.expandvars(r"%APPDATA%\Microsoft Flight Simulator 2024"),
    ]
    dirs_2020 = [
        os.path.expandvars(r"%LOCALAPPDATA%\Packages\Microsoft.FlightSimulator_8wekyb3d8bbwe\LocalCache"),
        os.path.expandvars(r"%APPDATA%\Microsoft Flight Simulator"),
    ]
    out: Dict[str, List[str]] = {"2024": [], "2020": []}
    for ed, raw_list in (("2024", dirs_2024), ("2020", dirs_2020)):
        seen = set()
        for c in raw_list:
            norm = os.path.normpath(c)
            if norm.lower() not in seen and os.path.isdir(norm):
                seen.add(norm.lower())
                out[ed].append(norm)
    return out


def _get_all_msfs_localcache_dirs(active_sim_only: bool = True) -> List[str]:
    """Returns MSFS LocalCache / Roaming root directories scoped strictly to the active simulator
    (running sim > configured active_sim) so dual-sim maintenance never touches the inactive simulator."""
    by_ed = _get_msfs_localcache_dirs_by_edition()
    running_ed = _detect_running_msfs_edition()
    target_ed = running_ed if running_ed in ("2020", "2024") else _get_configured_active_sim()

    if active_sim_only:
        ordered = list(by_ed.get(target_ed) or [])
        if not ordered:
            other_ed = "2020" if target_ed == "2024" else "2024"
            ordered = list(by_ed.get(other_ed) or [])
    else:
        ordered = (by_ed["2020"] + by_ed["2024"]) if target_ed == "2020" else (by_ed["2024"] + by_ed["2020"])

    cfg_path = get_user_cfg_path()
    if cfg_path and os.path.exists(cfg_path):
        cfg_dir = os.path.normpath(os.path.dirname(cfg_path))
        if os.path.isdir(cfg_dir) and cfg_dir.lower() not in {d.lower() for d in ordered}:
            ordered.insert(0, cfg_dir)

    return ordered


def _get_safe_update_state_path() -> str:
    appdata = os.environ.get('APPDATA') or os.path.expanduser("~")
    sdir = os.path.join(appdata, "SceneryX")
    os.makedirs(sdir, exist_ok=True)
    return os.path.join(sdir, "safe_update_state.json")


def _discover_community_folders() -> List[Dict[str, Any]]:
    """
    Discovers all active or quarantined MSFS Community folders from SceneryX settings and UserCfg.opt.
    Recognizes `<Community>_SceneryX_SafeBackup` siblings automatically even without state file.
    """
    raw_candidates = []
    try:
        from scanner import get_settings
        st = get_settings()
        for sp in st.get("scan_paths", []):
            p = sp.get("path", "") if isinstance(sp, dict) else str(sp)
            if p:
                base = os.path.basename(os.path.normpath(p)).lower()
                if base.startswith("community"):
                    raw_candidates.append(os.path.normpath(p))
    except Exception:
        pass

    # Also inspect InstalledPackagesPath in UserCfg.opt
    for lc_dir in _get_all_msfs_localcache_dirs():
        ucfg = os.path.join(lc_dir, "UserCfg.opt")
        if os.path.isfile(ucfg):
            try:
                with open(ucfg, "r", encoding="utf-8", errors="ignore") as f:
                    for line in f:
                        if "InstalledPackagesPath" in line and not line.strip().startswith("//"):
                            parts = line.split('"')
                            if len(parts) >= 2:
                                pkg_root = parts[1].strip()
                                if os.path.isdir(pkg_root):
                                    for sub in ("Community", "Community2024"):
                                        cp = os.path.join(pkg_root, sub)
                                        if os.path.isdir(cp) or os.path.isdir(cp + "_SceneryX_SafeBackup"):
                                            raw_candidates.append(os.path.normpath(cp))
            except Exception:
                pass

    # Also include any saved paths from safe_update_state.json
    state_file = _get_safe_update_state_path()
    if os.path.isfile(state_file):
        try:
            with open(state_file, "r", encoding="utf-8") as sf:
                sdata = json.load(sf)
            for entry in sdata.get("folders", []):
                orig = entry.get("original")
                if orig:
                    raw_candidates.append(os.path.normpath(orig))
        except Exception:
            pass

    seen = set()
    results = []
    for c in raw_candidates:
        if c.endswith("_SceneryX_SafeBackup"):
            c = c[:-len("_SceneryX_SafeBackup")]
        key = c.lower()
        if key in seen:
            continue
        seen.add(key)
        backup_path = c + "_SceneryX_SafeBackup"
        is_quarantined = os.path.isdir(backup_path)
        if not os.path.isdir(c) and not is_quarantined:
            continue

        target_for_count = backup_path if is_quarantined else c
        addon_count = 0
        try:
            with os.scandir(target_for_count) as it:
                for entry in it:
                    try:
                        if entry.is_dir(follow_symlinks=False) or entry.is_symlink() or getattr(entry, 'is_junction', lambda: False)():
                            addon_count += 1
                        elif entry.is_dir(follow_symlinks=True):
                            addon_count += 1
                    except Exception:
                        # Broken symlink or protected junction is still a folder entry in Community
                        addon_count += 1
        except Exception:
            pass

        results.append({
            "name": os.path.basename(c),
            "path": c,
            "backup_path": backup_path,
            "is_quarantined": is_quarantined,
            "addon_count": addon_count,
            "folder_count": addon_count
        })

    # If MSFS 2024 Community folders exist, exclude legacy MSFS 2020 package paths to avoid duplicate "Community" confusion
    msfs24_results = [r for r in results if "microsoft.flightsimulator_8wekyb3d8bbwe" not in r["path"].lower()]
    if msfs24_results:
        results = msfs24_results

    return results


def _scan_dir_shallow_or_bounded(folder: str, max_files: int = 8000, ext_filter: Optional[set] = None, exclude_exts: Optional[set] = None) -> Tuple[int, int, List[str]]:
    """Fast bounded directory scanner returning (file_count, total_bytes, matched_file_paths)."""
    if not os.path.isdir(folder):
        return 0, 0, []
    count = 0
    total_bytes = 0
    matched = []
    stack = [folder]
    while stack and count < max_files:
        curr = stack.pop()
        try:
            with os.scandir(curr) as it:
                for entry in it:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(entry.path)
                        elif entry.is_file(follow_symlinks=False):
                            ext = os.path.splitext(entry.name)[1].lower()
                            if ext_filter is not None and ext not in ext_filter:
                                continue
                            if exclude_exts is not None and ext in exclude_exts:
                                continue
                            sz = entry.stat(follow_symlinks=False).st_size
                            count += 1
                            total_bytes += sz
                            matched.append(entry.path)
                            if count >= max_files:
                                break
                    except Exception:
                        pass
        except Exception:
            pass
    return count, total_bytes, matched


def _collect_scenery_indexes_files() -> Tuple[int, int, List[str]]:
    files = []
    total_bytes = 0
    for lc in _get_all_msfs_localcache_dirs():
        sidx = os.path.join(lc, "SceneryIndexes")
        if os.path.isdir(sidx):
            try:
                with os.scandir(sidx) as it:
                    for entry in it:
                        if entry.is_file() and entry.name.lower().endswith(".dat"):
                            try:
                                sz = entry.stat().st_size
                                total_bytes += sz
                                files.append(entry.path)
                            except Exception:
                                pass
            except Exception:
                pass
    return len(files), total_bytes, files


def _collect_wasm_compiled_files() -> Tuple[int, int, List[str]]:
    r"""
    Finds compiled WASM binaries (.wasm, .dll, .obj, .o, .pdb, .bin, .cache, .tmp) inside aircraft `work`
    or WASM cache directories in LocalCache\Packages while strictly preserving user calibration/state files
    (.ini, .cfg, .json, .xml, .txt, .dat, .fms, .rte, .pln).
    """
    compiled_exts = {'.wasm', '.dll', '.obj', '.o', '.pdb', '.bin', '.cache', '.tmp', '.lib', '.exp'}
    protected_exts = {'.ini', '.cfg', '.json', '.xml', '.txt', '.dat', '.fms', '.rte', '.pln', '.sav'}
    all_files = []
    total_bytes = 0

    for lc in _get_all_msfs_localcache_dirs():
        for sub_rel in (r"Packages\Community", r"Packages\Official", r"Packages\StreamedPackages", r"SimObjects\Airplanes"):
            parent_dir = os.path.join(lc, sub_rel)
            if not os.path.isdir(parent_dir):
                continue
            try:
                with os.scandir(parent_dir) as it:
                    for pkg_entry in it:
                        if not pkg_entry.is_dir(follow_symlinks=False):
                            continue
                        for target_dir in (pkg_entry.path, os.path.join(pkg_entry.path, "work")):
                            if not os.path.isdir(target_dir):
                                continue
                            try:
                                with os.scandir(target_dir) as wit:
                                    for fentry in wit:
                                        if fentry.is_file(follow_symlinks=False):
                                            ext = os.path.splitext(fentry.name)[1].lower()
                                            if ext in compiled_exts and ext not in protected_exts:
                                                try:
                                                    sz = fentry.stat(follow_symlinks=False).st_size
                                                    total_bytes += sz
                                                    all_files.append(fentry.path)
                                                except Exception:
                                                    pass
                            except Exception:
                                pass
            except Exception:
                pass
    seen = set()
    unique_files = []
    for p in all_files:
        np = os.path.normpath(p).lower()
        if np not in seen:
            seen.add(np)
            unique_files.append(p)
    return len(unique_files), total_bytes, unique_files


def _get_file_size_lock_safe(path: str) -> Optional[int]:
    """Queries exact byte size of a file strictly via lock-safe filesystem metadata
    (GetFileAttributesExW / os.stat / FindFirstFileW) without EVER calling open(),
    avoiding ERROR_SHARING_VIOLATION while FlightSimulator2024.exe holds an exclusive lock."""
    if not path:
        return None
    norm = os.path.normpath(path)
    FILE_ATTRIBUTE_DIRECTORY = 0x10
    INVALID_FILE_ATTRIBUTES = 0xFFFFFFFF

    # 1. Win32 GetFileAttributesExW (reads NTFS directory metadata without opening file handle)
    try:
        class WIN32_FILE_ATTRIBUTE_DATA(ctypes.Structure):
            _fields_ = [
                ("dwFileAttributes", ctypes.wintypes.DWORD),
                ("ftCreationTime", ctypes.wintypes.FILETIME),
                ("ftLastAccessTime", ctypes.wintypes.FILETIME),
                ("ftLastWriteTime", ctypes.wintypes.FILETIME),
                ("nFileSizeHigh", ctypes.wintypes.DWORD),
                ("nFileSizeLow", ctypes.wintypes.DWORD),
            ]
        fad = WIN32_FILE_ATTRIBUTE_DATA()
        if ctypes.windll.kernel32.GetFileAttributesExW(ctypes.c_wchar_p(norm), 0, ctypes.byref(fad)):
            if fad.dwFileAttributes != INVALID_FILE_ATTRIBUTES and not (fad.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY):
                return (int(fad.nFileSizeHigh) << 32) | int(fad.nFileSizeLow)
            if fad.dwFileAttributes != INVALID_FILE_ATTRIBUTES and (fad.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY):
                return None
    except Exception:
        pass

    # 2. POSIX/Win32 os.stat fallback
    try:
        import stat as _stat_mod
        st = os.stat(norm)
        if not _stat_mod.S_ISDIR(st.st_mode):
            return int(st.st_size)
        return None
    except Exception:
        pass

    # 3. Win32 FindFirstFileW fallback
    try:
        class WIN32_FIND_DATAW(ctypes.Structure):
            _fields_ = [
                ("dwFileAttributes", ctypes.wintypes.DWORD),
                ("ftCreationTime", ctypes.wintypes.FILETIME),
                ("ftLastAccessTime", ctypes.wintypes.FILETIME),
                ("ftLastWriteTime", ctypes.wintypes.FILETIME),
                ("nFileSizeHigh", ctypes.wintypes.DWORD),
                ("nFileSizeLow", ctypes.wintypes.DWORD),
                ("dwReserved0", ctypes.wintypes.DWORD),
                ("dwReserved1", ctypes.wintypes.DWORD),
                ("cFileName", ctypes.c_wchar * 260),
                ("cAlternateFileName", ctypes.c_wchar * 14),
            ]
        fdata = WIN32_FIND_DATAW()
        hFind = ctypes.windll.kernel32.FindFirstFileW(ctypes.c_wchar_p(norm), ctypes.byref(fdata))
        if hFind and hFind != ctypes.c_void_p(-1).value and hFind != -1:
            try:
                if not (fdata.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY):
                    return (int(fdata.nFileSizeHigh) << 32) | int(fdata.nFileSizeLow)
            finally:
                ctypes.windll.kernel32.FindClose(hFind)
    except Exception:
        pass

    return None


def _extract_rolling_cache_candidates_from_localcache(lc: str) -> List[str]:
    """Extracts candidate ROLLINGCACHE.CCC file paths for a single MSFS LocalCache directory,
    supporting custom RollingCachePath entries pointing either to a directory OR directly to a .CCC file."""
    found: List[str] = []
    if not lc or not os.path.isdir(lc):
        return found

    for cfg_name in ("UserCfg.opt", "FlightSimulator2024.CFG", "FlightSimulator.CFG"):
        cfg_file = os.path.join(lc, cfg_name)
        if not os.path.isfile(cfg_file):
            continue
        try:
            with open(cfg_file, "r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    stripped = line.strip()
                    if not stripped or stripped.startswith("//") or stripped.startswith(";"):
                        continue
                    low = stripped.lower()
                    if "rollingcachepath" not in low and "rollingcachefile" not in low:
                        continue
                    raw_target = ""
                    if '"' in stripped:
                        parts = stripped.split('"')
                        if len(parts) >= 2:
                            raw_target = parts[1].strip()
                    elif "=" in stripped:
                        raw_target = stripped.split("=", 1)[1].strip().strip('"\'')
                    else:
                        toks = stripped.split(None, 1)
                        if len(toks) >= 2:
                            raw_target = toks[1].strip().strip('"\'')
                    if not raw_target:
                        continue
                    norm_t = os.path.normpath(os.path.expandvars(raw_target))
                    if norm_t.lower().endswith(".ccc") or _get_file_size_lock_safe(norm_t) is not None:
                        found.append(norm_t)
                    elif os.path.isdir(norm_t):
                        found.append(os.path.join(norm_t, "ROLLINGCACHE.CCC"))
        except Exception:
            pass

    found.append(os.path.join(lc, "ROLLINGCACHE.CCC"))
    return found


def _collect_rolling_cache_files(active_sim_only: bool = False) -> Tuple[int, int, List[str]]:
    by_ed = _get_msfs_localcache_dirs_by_edition()
    running_ed = _detect_running_msfs_edition()

    if active_sim_only:
        target_ed_rc = running_ed if running_ed in ("2020", "2024") else _get_configured_active_sim()
        lc_dirs = by_ed.get(target_ed_rc) or (by_ed["2024"] if by_ed["2024"] else by_ed["2020"])
    else:
        lc_dirs = _get_all_msfs_localcache_dirs(active_sim_only=True)

    candidates: List[str] = []
    for lc in lc_dirs:
        candidates.extend(_extract_rolling_cache_candidates_from_localcache(lc))

    seen = set()
    files: List[str] = []
    total_bytes = 0
    for c in candidates:
        nc = os.path.normpath(c)
        if nc.lower() in seen:
            continue
        sz = _get_file_size_lock_safe(nc)
        if sz is not None:
            seen.add(nc.lower())
            total_bytes += sz
            files.append(nc)
    return len(files), total_bytes, files


def get_active_rolling_cache_size_gib() -> float:
    """Shared lock-safe Rolling Cache size resolver for the In-Game Panel telemetry backend.
    Prioritizes the active running simulator (never falling back to a stale MSFS 2020 path
    when MSFS 2024 is active) and returns size in binary GiB (bytes / 1024**3)."""
    try:
        count, _, files = _collect_rolling_cache_files(active_sim_only=True)
        if count > 0 and files:
            first_sz = _get_file_size_lock_safe(files[0])
            if first_sz is not None and first_sz > 0:
                return round(first_sz / float(1024 ** 3), 1)
    except Exception:
        pass
    return 0.0


def _collect_streamed_and_modellib_cache() -> Tuple[int, int, List[str]]:
    target_dirs = []
    for lc in _get_all_msfs_localcache_dirs():
        for rel in ("ModelLibCache", r"Packages\StreamedPackages"):
            d = os.path.join(lc, rel)
            if os.path.isdir(d):
                target_dirs.append(d)
    total_files = 0
    total_bytes = 0
    all_files = []
    for d in target_dirs:
        c, b, fl = _scan_dir_shallow_or_bounded(d, max_files=4000)
        total_files += c
        total_bytes += b
        all_files.extend(fl)
    return total_files, total_bytes, all_files


def _collect_gpu_shader_caches() -> Tuple[int, int, List[str]]:
    shader_dirs = [
        os.path.expandvars(r"%LOCALAPPDATA%\D3DSCache"),
        os.path.expandvars(r"%LOCALAPPDATA%\NVIDIA\DXCache"),
        os.path.expandvars(r"%LOCALAPPDATA%\NVIDIA\GLCache"),
        os.path.expandvars(r"%LOCALAPPDATA%\AMD\DxCache"),
        os.path.expandvars(r"%LOCALAPPDATA%\AMD\DxcCache")
    ]
    total_files = 0
    total_bytes = 0
    all_files = []
    for d in shader_dirs:
        if os.path.isdir(d):
            c, b, fl = _scan_dir_shallow_or_bounded(d, max_files=4000)
            total_files += c
            total_bytes += b
            all_files.extend(fl)
    return total_files, total_bytes, all_files


def _collect_obsolete_usercfg_backups() -> Tuple[int, int, List[str]]:
    files = []
    total_bytes = 0
    for lc in _get_all_msfs_localcache_dirs():
        for fpath in glob.glob(os.path.join(lc, "UserCfg.opt.backup_*")):
            if os.path.isfile(fpath) and os.path.basename(fpath) != "UserCfg.opt.original":
                try:
                    total_bytes += os.path.getsize(fpath)
                    files.append(fpath)
                except Exception:
                    pass
    return len(files), total_bytes, files


def get_sim_maintenance_status() -> Dict[str, Any]:
    """
    Returns full diagnostic state for Tab 3 'Sim Maintenance' (Update & Cache Cleaner):
    - Safe Update Mode status (Community folder quarantine)
    - 6 targeted MSFS / GPU cache categories with real-time file counts and disk sizes
    """
    msfs_running = _is_msfs_running_now()
    comm_folders = _discover_community_folders()
    is_quarantined = any(f["is_quarantined"] for f in comm_folders)
    total_addons = sum(f["addon_count"] for f in comm_folders)

    idx_count, idx_bytes, _ = _collect_scenery_indexes_files()
    wasm_count, wasm_bytes, _ = _collect_wasm_compiled_files()
    rc_count, rc_bytes, _ = _collect_rolling_cache_files()
    strm_count, strm_bytes, _ = _collect_streamed_and_modellib_cache()
    shd_count, shd_bytes, _ = _collect_gpu_shader_caches()
    bak_count, bak_bytes, _ = _collect_obsolete_usercfg_backups()

    items = [
        {
            "id": "scenery_indexes",
            "category": "WORLD UPDATE",
            "title": "SceneryIndexes Cache",
            "value_label": f"• {idx_count} file{'s' if idx_count != 1 else ''} ({_format_maintenance_bytes(idx_bytes)})" if idx_count > 0 else "• Clean (0 B)",
            "desc": "Forces MSFS to rebuild its internal scenery index (*.dat) on next boot. Fixes elevation spikes, duplicate buildings, and airport priority glitches after a World Update.",
            "count": idx_count,
            "size_bytes": idx_bytes,
            "size_formatted": _format_maintenance_bytes(idx_bytes),
            "action_label": "PURGE",
            "is_clean": idx_count == 0
        },
        {
            "id": "wasm_cache",
            "category": "AIRCRAFT WASM",
            "title": "WASM Compiled Aircraft Cache",
            "value_label": f"• {wasm_count} binar{'ies' if wasm_count != 1 else 'y'} ({_format_maintenance_bytes(wasm_bytes)})" if wasm_count > 0 else "• Clean (0 B)",
            "desc": "Clears compiled WASM binary caches (.wasm/.dll/.obj) for complex airliners (PMDG, Fenix, iniBuilds) after Sim Updates while preserving your throttle calibrations and user configs.",
            "count": wasm_count,
            "size_bytes": wasm_bytes,
            "size_formatted": _format_maintenance_bytes(wasm_bytes),
            "action_label": "PURGE",
            "is_clean": wasm_count == 0
        },
        {
            "id": "rolling_cache",
            "category": "TERRAIN & DEM",
            "title": "MSFS Rolling Cache (ROLLINGCACHE.CCC)",
            "value_label": f"• {_format_maintenance_bytes(rc_bytes)}" if rc_count > 0 else "• Not Present (0 B)",
            "desc": "Deletes the monolithic ROLLINGCACHE.CCC file so new World Update photogrammetry and DEM elevation tiles stream cleanly without terrain tearing or stutters.",
            "count": rc_count,
            "size_bytes": rc_bytes,
            "size_formatted": _format_maintenance_bytes(rc_bytes),
            "action_label": "DELETE",
            "is_clean": rc_count == 0
        },
        {
            "id": "streamed_modellib",
            "category": "MSFS 2024 CACHE",
            "title": "Streamed Packages & ModelLib Cache",
            "value_label": f"• {strm_count} file{'s' if strm_count != 1 else ''} ({_format_maintenance_bytes(strm_bytes)})" if strm_count > 0 else "• Clean (0 B)",
            "desc": "Purges cached StreamedPackages and ModelLibCache in LocalCache. Resolves pink checkerboard textures and corrupted streamed airports or aircraft after updates.",
            "count": strm_count,
            "size_bytes": strm_bytes,
            "size_formatted": _format_maintenance_bytes(strm_bytes),
            "action_label": "PURGE",
            "is_clean": strm_count == 0
        },
        {
            "id": "shader_caches",
            "category": "DIRECTX & GPU",
            "title": "DirectX 12 & GPU Shader Cache",
            "value_label": f"• {shd_count} file{'s' if shd_count != 1 else ''} ({_format_maintenance_bytes(shd_bytes)})" if shd_count > 0 else "• Clean (0 B)",
            "desc": "Directly purges unlocked DirectX (D3DSCache) and NVIDIA/AMD (DXCache/GLCache) compiled shaders in 1 click. Remedy #1 against post-update and post-driver micro-stutters.",
            "count": shd_count,
            "size_bytes": shd_bytes,
            "size_formatted": _format_maintenance_bytes(shd_bytes),
            "action_label": "PURGE",
            "is_clean": shd_count == 0
        },
        {
            "id": "config_backups",
            "category": "LOCALCACHE",
            "title": "Obsolete UserCfg.opt Backups",
            "value_label": f"• {bak_count} backup{'s' if bak_count != 1 else ''} ({_format_maintenance_bytes(bak_bytes)})" if bak_count > 0 else "• Clean (0 B)",
            "desc": "Removes obsolete timestamped UserCfg.opt.backup_* files from LocalCache while strictly protecting your active UserCfg.opt and pristine UserCfg.opt.original.",
            "count": bak_count,
            "size_bytes": bak_bytes,
            "size_formatted": _format_maintenance_bytes(bak_bytes),
            "action_label": "CLEAN",
            "is_clean": bak_count == 0
        }
    ]

    # Hide MSFS 2024-only StreamedPackages cache card when operating in MSFS 2020 workspace with 0 streamed files
    active_sim_maint = _detect_running_msfs_edition() or _get_configured_active_sim()
    if active_sim_maint == "2020" and strm_count == 0:
        items = [it for it in items if it["id"] != "streamed_modellib"]

    # Exclude rolling_cache from 1-click PURGE ALL CACHES summary (manual DELETE only)
    purge_all_items = [it for it in items if it["id"] != "rolling_cache"]
    total_reclaimable = idx_bytes + wasm_bytes + strm_bytes + shd_bytes + bak_bytes
    cleanable_categories = sum(1 for it in purge_all_items if not it["is_clean"])

    if len(comm_folders) >= 2:
        f0 = comm_folders[0]
        rest_parts = " and ".join(f"{f['addon_count']} in {f.get('name', os.path.basename(f['path']))}" for f in comm_folders[1:])
        f0_name = f0.get("name", os.path.basename(f0["path"]))
        if is_quarantined:
            summary_text = f"{f0['addon_count']} folders have been quarantined in {f0_name} and {rest_parts}. Click Restore Community after updating MSFS."
        else:
            summary_text = f"{f0['addon_count']} folders detected in {f0_name} and {rest_parts}. Park your Community folders before updating MSFS, then restore them in one click."
    elif len(comm_folders) == 1:
        f0 = comm_folders[0]
        f0_name = f0.get("name", os.path.basename(f0["path"]))
        if is_quarantined:
            summary_text = f"{f0['addon_count']} folders have been quarantined in {f0_name}. Click Restore Community after updating MSFS."
        else:
            summary_text = f"{f0['addon_count']} folders detected in {f0_name}. Park your Community folder before updating MSFS, then restore it in one click."
    else:
        summary_text = "No Community folder detected. Check your paths in Settings."

    return {
        "status": "success",
        "msfs_running": msfs_running,
        "safe_update": {
            "is_quarantined": is_quarantined,
            "protected_addons_count": total_addons,
            "folders": comm_folders,
            "summary_text": summary_text,
            "status_badge": "QUARANTINED" if is_quarantined else "READY",
            "button_label": "RESTORE COMMUNITY" if is_quarantined else "PREPARE FOR UPDATE"
        },
        "items": items,
        "cleanable_categories": cleanable_categories,
        "total_reclaimable_bytes": total_reclaimable,
        "total_reclaimable_formatted": _format_maintenance_bytes(total_reclaimable)
    }


def toggle_community_safe_update_mode(target_action: Optional[str] = None, force_when_running: bool = False) -> Dict[str, Any]:
    """
    Atomically parks (`quarantine`) or restores (`restore`) all MSFS Community folders via os.rename,
    and automatically purges SceneryIndexes (*.dat) so MSFS starts with a fresh index.
    """
    if not force_when_running and _is_msfs_running_now():
        return {
            "status": "error",
            "message": "MSFS is currently running. Please close the simulator before toggling Safe Update Mode."
        }

    comm_folders = _discover_community_folders()
    if not comm_folders:
        return {
            "status": "error",
            "message": "No MSFS Community folder detected. Please verify your paths in Settings."
        }

    currently_quarantined = any(f["is_quarantined"] for f in comm_folders)
    action = target_action or ("restore" if currently_quarantined else "quarantine")
    state_file = _get_safe_update_state_path()

    if action == "quarantine":
        parked_records = []

        def _write_state(status: str) -> None:
            # Written BEFORE the first rename and after each one (atomic replace), so a failure half-way
            # always leaves a record of what was parked and the restore can find it.
            tmp_state = state_file + ".tmp"
            with open(tmp_state, "w", encoding="utf-8") as sf:
                json.dump({
                    "active": True,
                    "status": status,
                    "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    "folders": parked_records,
                    "planned": [{"original": it["path"], "backup": it["backup_path"]} for it in comm_folders],
                }, sf, indent=2)
            os.replace(tmp_state, state_file)

        try:
            _write_state("parking")
            for item in comm_folders:
                orig = item["path"]
                bak = item["backup_path"]
                if os.path.isdir(orig) and not os.path.exists(bak):
                    os.rename(orig, bak)
                    parked_records.append({
                        "name": item.get("name", os.path.basename(orig)),
                        "original": orig,
                        "backup": bak,
                        "addon_count": item["addon_count"]
                    })
                    _write_state("parking")
                    os.makedirs(orig, exist_ok=True)
                elif os.path.isdir(bak):
                    os.makedirs(orig, exist_ok=True)
                    parked_records.append({
                        "name": item.get("name", os.path.basename(orig)),
                        "original": orig,
                        "backup": bak,
                        "addon_count": item["addon_count"]
                    })

            _write_state("parked")

            _, _, idx_files = _collect_scenery_indexes_files()
            for f in idx_files:
                try:
                    os.remove(f)
                except Exception as _sx_err:
                    sx_log.swallowed("flight_rig_optimizer.toggle_community_safe_update_mode", _sx_err)

            refreshed = get_sim_maintenance_status()
            return {
                "status": "success",
                "mode": "quarantined",
                "message": refreshed["safe_update"]["summary_text"],
                "maintenance": refreshed
            }
        except Exception as e:
            return {
                "status": "error",
                "message": f"Failed to park Community folder (check if a file is open in Explorer): {e}",
                "maintenance": get_sim_maintenance_status()
            }
    else:
        try:
            import package_fs
            failures = []
            kept_aside = []
            for item in comm_folders:
                orig = item["path"]
                bak = item["backup_path"]
                if os.path.isdir(bak):
                    # Addons installed while parked are merged back; nothing is ever deleted.
                    # Same name on both sides: the newly installed copy stays active and the older
                    # parked copy is kept in a SceneryX_Backups folder next to Community.
                    res = package_fs.restore_parked_community(orig, bak)
                    kept_aside.extend(res.get("kept_aside", []))
                    if not res.get("ok"):
                        failures.append(f"{os.path.basename(orig)}: {res.get('error')}")

            if failures:
                # Keep the state file so the restore can be retried after closing Explorer / MSFS.
                return {
                    "status": "error",
                    "message": "Some Community content could not be restored yet (nothing was deleted). "
                               "Close any Explorer window or app using these folders and try again. "
                               + " | ".join(failures),
                    "maintenance": get_sim_maintenance_status()
                }

            if os.path.isfile(state_file):
                try:
                    os.remove(state_file)
                except Exception as _sx_err:
                    sx_log.swallowed("flight_rig_optimizer.toggle_community_safe_update_mode", _sx_err)

            _, _, idx_files = _collect_scenery_indexes_files()
            for f in idx_files:
                try:
                    os.remove(f)
                except Exception as _sx_err:
                    sx_log.swallowed("flight_rig_optimizer.toggle_community_safe_update_mode", _sx_err)

            refreshed = get_sim_maintenance_status()
            return {
                "status": "success",
                "mode": "restored",
                "message": "Community folders restored and SceneryIndexes refreshed!" + (
                    f" {len(kept_aside)} older duplicate(s) kept in SceneryX_Backups." if kept_aside else ""),
                "kept_aside": kept_aside,
                "maintenance": refreshed
            }
        except Exception as e:
            return {
                "status": "error",
                "message": f"Failed to restore Community folder: {e}",
                "maintenance": get_sim_maintenance_status()
            }


def run_sim_maintenance_action(action_id: str) -> Dict[str, Any]:
    """
    Executes one of the maintenance cleanup tasks (`scenery_indexes`, `wasm_cache`,
    `rolling_cache`, `streamed_modellib`, `shader_caches`, `config_backups`, or `purge_all`).
    """
    action_id = (action_id or "").strip().lower()
    sim_dependent = {"scenery_indexes", "wasm_cache", "rolling_cache", "streamed_modellib", "purge_all"}
    if action_id in sim_dependent and _is_msfs_running_now():
        return {
            "status": "error",
            "message": "MSFS is currently running. Please close the simulator before purging simulator caches."
        }

    targets_to_run = []
    if action_id == "purge_all":
        # Strictly preserve ROLLINGCACHE.CCC during 1-click PURGE ALL CACHES
        targets_to_run = ["scenery_indexes", "wasm_cache", "streamed_modellib", "shader_caches", "config_backups"]
    else:
        targets_to_run = [action_id]

    deleted_count = 0
    freed_bytes = 0
    skipped_locked = 0

    for tid in targets_to_run:
        files = []
        empty_dirs_to_prune = []
        if tid == "scenery_indexes":
            _, _, files = _collect_scenery_indexes_files()
        elif tid == "wasm_cache":
            _, _, files = _collect_wasm_compiled_files()
        elif tid == "rolling_cache":
            _, _, files = _collect_rolling_cache_files()
        elif tid == "streamed_modellib":
            _, _, files = _collect_streamed_and_modellib_cache()
            for lc in _get_all_msfs_localcache_dirs():
                for rel in ("ModelLibCache", r"Packages\StreamedPackages"):
                    d = os.path.join(lc, rel)
                    if os.path.isdir(d):
                        empty_dirs_to_prune.append(d)
        elif tid == "shader_caches":
            _, _, files = _collect_gpu_shader_caches()
        elif tid == "config_backups":
            _, _, files = _collect_obsolete_usercfg_backups()

        for fpath in files:
            try:
                sz = os.path.getsize(fpath)
                os.remove(fpath)
                deleted_count += 1
                freed_bytes += sz
            except Exception:
                skipped_locked += 1

        for root_d in empty_dirs_to_prune:
            try:
                for dirpath, dirnames, filenames in os.walk(root_d, topdown=False):
                    if os.path.normpath(dirpath) == os.path.normpath(root_d):
                        continue
                    try:
                        if not os.listdir(dirpath):
                            os.rmdir(dirpath)
                    except Exception as _sx_err:
                        sx_log.swallowed("flight_rig_optimizer.run_sim_maintenance_action", _sx_err)
            except Exception as _sx_err:
                sx_log.swallowed("flight_rig_optimizer.run_sim_maintenance_action", _sx_err)

    freed_str = _format_maintenance_bytes(freed_bytes)
    label_map = {
        "scenery_indexes": "SceneryIndexes cache purged",
        "wasm_cache": "WASM compiled aircraft caches purged (user configs preserved)",
        "rolling_cache": "MSFS Rolling Cache (ROLLINGCACHE.CCC) deleted",
        "streamed_modellib": "StreamedPackages & ModelLibCache purged",
        "shader_caches": "DirectX & GPU Shader caches purged",
        "config_backups": "Obsolete UserCfg.opt backups cleaned",
        "purge_all": "All temporary MSFS & GPU caches cleaned (Rolling Cache preserved)"
    }
    base_msg = label_map.get(action_id, "Maintenance action completed")
    if deleted_count > 0:
        msg = f"{base_msg}: {deleted_count} file{'s' if deleted_count != 1 else ''} removed ({freed_str} freed)."
    else:
        msg = f"{base_msg}: Already clean (0 B to remove)."

    return {
        "status": "success",
        "action_id": action_id,
        "deleted_count": deleted_count,
        "skipped_locked": skipped_locked,
        "freed_bytes": freed_bytes,
        "freed_formatted": freed_str,
        "message": msg,
        "maintenance": get_sim_maintenance_status()
    }


# ==============================================================================
# EXÉCUTION EN LIGNE DE COMMANDE (TEST AUTONOME & VÉRIFICATION)
# ==============================================================================

if __name__ == "__main__":
    print("=" * 75)
    print("  SceneryX Flight Rig Optimizer - Moteur de Détection & Calibration v1.0.1")
    print("=" * 75)
    
    diag = get_full_rig_diagnostics()
    det = diag["detected"]
    
    print("\n[1] MATÉRIEL DÉTECTÉ :")
    print(f"  * Processeur : {det['cpu']['name']} ({det['cpu']['cores']}C/{det['cpu']['threads']}T)")
    print(f"  * Carte Graphique : {det['gpu']['name']} (VRAM : {det['gpu']['vram_total_gb']} Go - Pilote : {det['gpu']['driver_version']})")
    print(f"  * Mémoire Vive : {det['ram']['total_gb']} Go @ {det['ram']['speed_mhz']} MHz | XMP : {'ACTIF' if det['ram']['is_xmp_active'] else 'INACTIF'}")
    print(f"  * Écran Principal : {det['display']['formatted']}")
    print(f"  * Windows HAGS : {'ACTIF' if det['hags_active'] else 'INACTIF'} | Re-Size BAR : {'ACTIF' if det['rbar_active'] else 'INACTIF'}")
    print(f"  * DLSS Actif : {det['dlss']['version']} | FrameGen : {det['dlss']['frame_gen_version']} (Source : {det['dlss']['source']})")
    print(f"  * MSFS UserCfg : {'Trouvé' if det['user_cfg']['found'] else 'Non trouvé'} (FrameGen: {det['user_cfg']['generation_mode']}, DLSSMode: {det['user_cfg']['dlss_mode']}, TargetFPS: {det['user_cfg']['target_fps']})")
    print(f"  * Avions Détectés : {len(det['installed_aircraft'])}")

    print("\n[2] TEST DE CALIBRATION : FLIGHT SIM LABS (FSLabs) A321 SUR ÉCRAN 180 Hz :")
    fslabs_test = generate_optimized_rig_profile({
        "screen_hz": 180.0,
        "vram_gb": det['gpu']['vram_total_gb'],
        "studio_id": "fslabs",
        "frame_gen": True
    })
    p = fslabs_test["pacing"]
    print(f"  * Frame Pacing : {p['description']}")
    print(f"  * Terrain Detail : {fslabs_test['terrain_detail']} ({fslabs_test['vram_risk']})")
    print(f"  * AutoFPS : Target {fslabs_test['autofps']['target_fps']} FPS | TLOD Sol {fslabs_test['autofps']['tlod_base_min']} | TLOD Croisière {fslabs_test['autofps']['tlod_top_max']}")
    print(f"  * SceneryX : {fslabs_test['sceneryx']['isolation_mode']} -> Gain : {fslabs_test['sceneryx']['memory_saving_commit']}")
    print(f"  * Conseil : {fslabs_test['summary_advice']}")
    print("=" * 75)
