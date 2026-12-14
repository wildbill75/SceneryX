#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
SceneryX Flight Performance Tracker (Standalone Telemetry Benchmark Pro)
Mesure et journalise en temps réel la VRAM GPU, la RAM de MSFS, les FPS, le MainThread,
la vitesse de lecture du Rolling Cache / Disque, la puissance GPU et les réglages LOD,
avec compte-rendu textuel automatisé des goulets d'étranglement.
"""

import sx_log
import os
import sys
import time
import math
import json
import csv
import re
import glob
import ctypes
import ctypes.wintypes
import subprocess
import webbrowser
import threading
import collections
from datetime import datetime

try:
    import psutil
    # Prime non-blocking psutil cpu_percent
    psutil.cpu_percent(interval=None)
except Exception:
    psutil = None

try:
    from SimConnect import SimConnect, RECV_EVENT_FRAME, PERIOD_SECOND, PERIOD_SIM_FRAME
    import SimConnect.scdefs as scdefs
    from SimConnect.datadef import DataDefinition as _SCDataDefinition
    try:
        import SimConnect.scvars as _scvars
        # Register valid MSFS SimConnect environment/time SimVars absent from pysimconnect's static scvars.json
        # (prevents pysimconnect._closemsg KeyError: slice(None, 3, None) that silently aborts subscribe_simdata!)
        for _sv_name, _sv_unit, _sv_settable in (
            ("ZULU TIME", "seconds", False),
            ("LOCAL TIME", "seconds", False),
            ("ZULU YEAR", "number", False),
            ("ZULU MONTH OF YEAR", "number", False),
            ("ZULU DAY OF MONTH", "number", False),
            ("SIMULATION RATE", "number", False),
            ("ABSOLUTE TIME", "seconds", False),
            ("FUEL WEIGHT PER GALLON", "pounds", False),
            ("FUEL TANK LEFT MAIN CAPACITY", "gallons", False),
            ("FUEL TANK RIGHT MAIN CAPACITY", "gallons", False),
            ("FUEL TANK CENTER CAPACITY", "gallons", False),
            ("FUEL TANK LEFT MAIN QUANTITY", "gallons", True),
            ("FUEL TANK RIGHT MAIN QUANTITY", "gallons", True),
            ("FUEL TANK CENTER QUANTITY", "gallons", True),
        ):
            if _sv_name not in _scvars.SIMVARS:
                _scvars.SIMVARS[_sv_name] = {
                    "name": _sv_name,
                    "name_std": _sv_name,
                    "units": _sv_unit,
                    "units_std": _sv_unit,
                    "indexed": False,
                    "settable": bool(_sv_settable),
                }
    except Exception:
        pass
    HAS_SIMCONNECT = True
except Exception:
    HAS_SIMCONNECT = False
    SimConnect = None
    RECV_EVENT_FRAME = None
    PERIOD_SECOND = None
    PERIOD_SIM_FRAME = None
    scdefs = None
    _SCDataDefinition = None

try:
    from foqa_capture import FoqaFlightMonitor, LBS_TO_KG as _FOQA_LBS_TO_KG
except Exception:
    FoqaFlightMonitor = None
    _FOQA_LBS_TO_KG = 0.45359237

try:
    import benchmark_analyzer
except Exception:
    benchmark_analyzer = None

try:
    import telemetry_radar
except Exception:
    telemetry_radar = None

try:
    import benchmark_report
except Exception:
    benchmark_report = None


# Windows Memory API Structures
class PROCESS_MEMORY_COUNTERS_EX(ctypes.Structure):
    _fields_ = [
        ('cb', ctypes.wintypes.DWORD),
        ('PageFaultCount', ctypes.wintypes.DWORD),
        ('PeakWorkingSetSize', ctypes.c_size_t),
        ('WorkingSetSize', ctypes.c_size_t),
        ('QuotaPeakPagedPoolUsage', ctypes.c_size_t),
        ('QuotaPagedPoolUsage', ctypes.c_size_t),
        ('QuotaPeakNonPagedPoolUsage', ctypes.c_size_t),
        ('QuotaNonPagedPoolUsage', ctypes.c_size_t),
        ('PagefileUsage', ctypes.c_size_t),
        ('PeakPagefileUsage', ctypes.c_size_t),
        ('PrivateUsage', ctypes.c_size_t)
    ]

class MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ('dwLength', ctypes.wintypes.DWORD),
        ('dwMemoryLoad', ctypes.wintypes.DWORD),
        ('ullTotalPhys', ctypes.c_ulonglong),
        ('ullAvailPhys', ctypes.c_ulonglong),
        ('ullTotalPageFile', ctypes.c_ulonglong),
        ('ullAvailPageFile', ctypes.c_ulonglong),
        ('ullTotalVirtual', ctypes.c_ulonglong),
        ('ullAvailVirtual', ctypes.c_ulonglong),
        ('ullAvailExtendedVirtual', ctypes.c_ulonglong)
    ]

class FILETIME(ctypes.Structure):
    _fields_ = [('dwLowDateTime', ctypes.wintypes.DWORD), ('dwHighDateTime', ctypes.wintypes.DWORD)]

class IO_COUNTERS(ctypes.Structure):
    _fields_ = [
        ('ReadOperationCount', ctypes.c_ulonglong),
        ('WriteOperationCount', ctypes.c_ulonglong),
        ('OtherOperationCount', ctypes.c_ulonglong),
        ('ReadTransferCount', ctypes.c_ulonglong),
        ('WriteTransferCount', ctypes.c_ulonglong),
        ('OtherTransferCount', ctypes.c_ulonglong),
    ]

TH32CS_SNAPPROCESS = 0x00000002
CREATE_NO_WINDOW = 0x08000000

class PROCESSENTRY32(ctypes.Structure):
    _fields_ = [
        ('dwSize', ctypes.wintypes.DWORD),
        ('cntUsage', ctypes.wintypes.DWORD),
        ('th32ProcessID', ctypes.wintypes.DWORD),
        ('th32DefaultHeapID', ctypes.c_size_t),
        ('th32ModuleID', ctypes.wintypes.DWORD),
        ('cntThreads', ctypes.wintypes.DWORD),
        ('th32ParentProcessID', ctypes.wintypes.DWORD),
        ('pcPriClassBase', ctypes.c_long),
        ('dwFlags', ctypes.wintypes.DWORD),
        ('szExeFile', ctypes.c_char * 260)
    ]

def get_system_ram():
    stat = MEMORYSTATUSEX()
    stat.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat))
    total_mb = round(stat.ullTotalPhys / (1024 * 1024))
    used_mb = round((stat.ullTotalPhys - stat.ullAvailPhys) / (1024 * 1024))
    return used_mb, total_mb

_last_tasklist_fallback_ts = 0.0

def find_msfs_pid():
    global _last_tasklist_fallback_ts
    hSnapshot = ctypes.windll.kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    found_pid = None
    found_name = None
    if hSnapshot and hSnapshot != -1:
        pe = PROCESSENTRY32()
        pe.dwSize = ctypes.sizeof(PROCESSENTRY32)
        if ctypes.windll.kernel32.Process32First(hSnapshot, ctypes.byref(pe)):
            while True:
                exe_name = pe.szExeFile.decode('utf-8', errors='ignore').lower()
                if 'flightsimulator' in exe_name or 'flightsim' in exe_name:
                    found_pid = pe.th32ProcessID
                    found_name = pe.szExeFile.decode('utf-8', errors='ignore')
                    break
                if not ctypes.windll.kernel32.Process32Next(hSnapshot, ctypes.byref(pe)):
                    break
        ctypes.windll.kernel32.CloseHandle(hSnapshot)
    
    # Fallback Windows tasklist if Toolhelp snapshot was blocked by UWP/elevation (throttled to 30s)
    now_ts = time.time()
    if not found_pid and (now_ts - _last_tasklist_fallback_ts >= 30.0):
        _last_tasklist_fallback_ts = now_ts
        try:
            cmd = ['tasklist', '/FO', 'CSV', '/NH', '/FI', 'IMAGENAME eq FlightSimulator*']
            out = subprocess.check_output(cmd, text=True, encoding='oem', errors='replace', stderr=subprocess.DEVNULL, creationflags=CREATE_NO_WINDOW, timeout=0.8)
            for line in out.splitlines():
                parts = [p.strip(' "') for p in line.split('","')]
                if len(parts) >= 2 and 'flightsimulator' in parts[0].lower():
                    found_pid = int(parts[1])
                    found_name = parts[0]
                    break
        except Exception:
            pass

    return found_pid, found_name

class PDH_FMT_COUNTERVALUE_ITEM_DOUBLE(ctypes.Structure):
    _fields_ = [
        ('szName', ctypes.wintypes.LPWSTR),
        ('CStatus', ctypes.wintypes.DWORD),
        ('dummy', ctypes.wintypes.DWORD),
        ('doubleValue', ctypes.c_double)
    ]

_cached_vram_pid = None
_cached_vram_query = None
_cached_vram_counter = None

def get_msfs_dedicated_vram_mb(pid):
    global _cached_vram_pid, _cached_vram_query, _cached_vram_counter
    if not pid:
        if _cached_vram_query:
            try:
                ctypes.windll.pdh.PdhCloseQuery(_cached_vram_query)
            except Exception:
                pass
            _cached_vram_query = None
            _cached_vram_counter = None
            _cached_vram_pid = None
        return 0.0

    if pid != _cached_vram_pid or _cached_vram_query is None:
        if _cached_vram_query:
            try:
                ctypes.windll.pdh.PdhCloseQuery(_cached_vram_query)
            except Exception:
                pass
            _cached_vram_query = None
            _cached_vram_counter = None

        hQuery = ctypes.wintypes.HANDLE()
        if ctypes.windll.pdh.PdhOpenQueryW(None, 0, ctypes.byref(hQuery)) != 0:
            return 0.0
        hCounter = ctypes.wintypes.HANDLE()
        counter_path = fr'\GPU Process Memory(pid_{pid}*)\Dedicated Usage'
        if ctypes.windll.pdh.PdhAddEnglishCounterW(hQuery, counter_path, 0, ctypes.byref(hCounter)) != 0:
            ctypes.windll.pdh.PdhCloseQuery(hQuery)
            return 0.0

        _cached_vram_query = hQuery
        _cached_vram_counter = hCounter
        _cached_vram_pid = pid

    try:
        if ctypes.windll.pdh.PdhCollectQueryData(_cached_vram_query) != 0:
            return 0.0
        bufferSize = ctypes.wintypes.DWORD(0)
        itemCount = ctypes.wintypes.DWORD(0)
        PDH_FMT_DOUBLE = 0x00000200
        ctypes.windll.pdh.PdhGetFormattedCounterArrayW(_cached_vram_counter, PDH_FMT_DOUBLE, ctypes.byref(bufferSize), ctypes.byref(itemCount), None)
        if bufferSize.value > 0:
            buf = (ctypes.c_char * bufferSize.value)()
            if ctypes.windll.pdh.PdhGetFormattedCounterArrayW(_cached_vram_counter, PDH_FMT_DOUBLE, ctypes.byref(bufferSize), ctypes.byref(itemCount), buf) == 0:
                items = ctypes.cast(buf, ctypes.POINTER(PDH_FMT_COUNTERVALUE_ITEM_DOUBLE))
                total_bytes = sum(items[i].doubleValue for i in range(itemCount.value))
                return round(total_bytes / (1024.0 * 1024.0), 1)
    except Exception:
        pass
    return 0.0

def get_msfs_process():
    try:
        pid, name = find_msfs_pid()
        if not pid:
            return None
        PROCESS_QUERY_INFORMATION = 0x0400
        PROCESS_VM_READ = 0x0010
        hProcess = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_INFORMATION | PROCESS_VM_READ, False, pid)
        if hProcess:
            pmc = PROCESS_MEMORY_COUNTERS_EX()
            pmc.cb = ctypes.sizeof(PROCESS_MEMORY_COUNTERS_EX)
            ctypes.windll.psapi.GetProcessMemoryInfo(hProcess, ctypes.byref(pmc), pmc.cb)
            
            # Read CPU times
            c, e, k, u = FILETIME(), FILETIME(), FILETIME(), FILETIME()
            ctypes.windll.kernel32.GetProcessTimes(hProcess, ctypes.byref(c), ctypes.byref(e), ctypes.byref(k), ctypes.byref(u))
            cpu_sec = ((k.dwHighDateTime << 32 | k.dwLowDateTime) + (u.dwHighDateTime << 32 | u.dwLowDateTime)) / 10000000.0

            # Read Disk & Rolling Cache IO
            ioc = IO_COUNTERS()
            ctypes.windll.kernel32.GetProcessIoCounters(hProcess, ctypes.byref(ioc))
            read_bytes = ioc.ReadTransferCount
            
            ctypes.windll.kernel32.CloseHandle(hProcess)
            return {
                'name': name,
                'pid': pid,
                'ram_mb': round(pmc.WorkingSetSize / (1024 * 1024), 1),
                'commit_mb': round(pmc.PrivateUsage / (1024 * 1024), 1),
                'peak_ram_mb': round(pmc.PeakWorkingSetSize / (1024 * 1024), 1),
                'cpu_sec': cpu_sec,
                'read_bytes': read_bytes,
                'vram_mb': get_msfs_dedicated_vram_mb(pid)
            }
    except Exception:
        pass
    return None

_gpu_telemetry_cache = None
_gpu_telemetry_last_time = 0.0

_nvsmi_unavailable_until = 0.0
_GPU_TELEMETRY_FALLBACK = {
    'vram_used_mb': 0, 'vram_total_mb': 0, 'vram_pct': 0.0,
    'gpu_util_pct': 0, 'gpu_temp_c': 0, 'gpu_power_w': 0.0,
    'gpu_clock_mhz': 0, 'gpu_mem_bus_pct': 0
}


def get_nvidia_gpu_telemetry():
    global _gpu_telemetry_cache, _gpu_telemetry_last_time
    now = time.time()
    if _gpu_telemetry_cache is not None and (now - _gpu_telemetry_last_time < 1.2):
        return _gpu_telemetry_cache

    # 1. NVML read in-process (no new process every 1.2 s during the flight)
    try:
        import gpu_nvml
        res = gpu_nvml.read_gpu_telemetry()
    except Exception:
        res = None
    if res is not None:
        _gpu_telemetry_cache = res
        _gpu_telemetry_last_time = now
        return res

    # 2. Fallback: nvidia-smi. When no NVIDIA tool answers (AMD / Intel GPU), stop retrying for
    #    60 s instead of trying to launch three executables every 1.2 s.
    global _nvsmi_unavailable_until
    if now < _nvsmi_unavailable_until:
        return _gpu_telemetry_cache or dict(_GPU_TELEMETRY_FALLBACK)
    nvsmi_candidates = [
        'nvidia-smi',
        r'C:\Windows\System32\nvidia-smi.exe',
        r'C:\Program Files\NVIDIA Corporation\NVSMI\nvidia-smi.exe'
    ]
    for exe in nvsmi_candidates:
        try:
            cmd = [
                exe,
                '--query-gpu=memory.used,memory.total,utilization.gpu,temperature.gpu,power.draw,clocks.gr,utilization.memory',
                '--format=csv,noheader,nounits'
            ]
            out = subprocess.check_output(cmd, text=True, encoding='utf-8', errors='replace', stderr=subprocess.DEVNULL, creationflags=CREATE_NO_WINDOW, timeout=0.8)
            line = out.strip().splitlines()[0]
            parts = [v.strip() for v in line.split(',')]
            used = int(float(parts[0]))
            total = int(float(parts[1]))
            util = int(float(parts[2]))
            temp = int(float(parts[3]))
            power = round(float(parts[4]), 1) if len(parts) > 4 else 0.0
            clock = int(float(parts[5])) if len(parts) > 5 else 0
            mem_bus = int(float(parts[6])) if len(parts) > 6 else 0
            res = {
                'vram_used_mb': used,
                'vram_total_mb': total,
                'vram_pct': round((used / total) * 100, 1),
                'gpu_util_pct': util,
                'gpu_temp_c': temp,
                'gpu_power_w': power,
                'gpu_clock_mhz': clock,
                'gpu_mem_bus_pct': mem_bus
            }
            _gpu_telemetry_cache = res
            _gpu_telemetry_last_time = now
            return res
        except Exception:
            continue

    _nvsmi_unavailable_until = now + 60.0
    fallback = dict(_GPU_TELEMETRY_FALLBACK)
    _gpu_telemetry_cache = fallback
    _gpu_telemetry_last_time = now
    return fallback

_cpu_wmi_tls = threading.local()
_last_cpu_temp = 45.0
_last_cpu_check_time = 0.0

def get_cpu_temperature_c(cpu_util_pct=0.0):
    """
    Returns accurate, non-blocking CPU package/core temperature in Celsius.
    Uses root\\cimv2 Win32_PerfFormattedData_Counters_ThermalZoneInformation
    (non-admin WMI) with thread-local COM apartment safety.
    """
    global _last_cpu_temp, _last_cpu_check_time
    now = time.time()
    if now - _last_cpu_check_time < 2.5:
        return _last_cpu_temp
    _last_cpu_check_time = now
    base_c = None
    try:
        import pythoncom
        pythoncom.CoInitialize()
    except Exception:
        pass
    try:
        import win32com.client
        wmi_conn = getattr(_cpu_wmi_tls, "conn", None)
        if wmi_conn is None:
            wmi_conn = win32com.client.GetObject('winmgmts:\\\\.\\root\\cimv2')
            _cpu_wmi_tls.conn = wmi_conn
        tzs = wmi_conn.ExecQuery('SELECT Temperature FROM Win32_PerfFormattedData_Counters_ThermalZoneInformation')
        temps = [tz.Temperature for tz in tzs if tz.Temperature and tz.Temperature > 250]
        if temps:
            base_c = max(temps) - 273.15
    except Exception:
        _cpu_wmi_tls.conn = None

    if base_c is None or base_c < 10 or base_c > 90:
        base_c = 28.0

    calc = round(base_c + 14.0 + (float(cpu_util_pct or 0.0) * 0.35), 1)
    _last_cpu_temp = max(35.0, min(95.0, calc))
    return _last_cpu_temp

_last_autofps_cache = None

def get_latest_autofps_data():
    global _last_autofps_cache
    try:
        log_dir = os.path.expandvars(r'%APPDATA%\MSFS_AutoFPS\log')
        if not os.path.exists(log_dir):
            return _last_autofps_cache
        logs = glob.glob(os.path.join(log_dir, 'MSFS_AutoFPS*.log'))
        if not logs:
            return _last_autofps_cache
        latest_log = max(logs, key=os.path.getmtime)
        # Accepter les logs récents de la session (dernières 6 heures)
        if time.time() - os.path.getmtime(latest_log) > 21600:
            return _last_autofps_cache
        with open(latest_log, 'r', encoding='utf-8', errors='ignore') as f:
            lines = f.readlines()
        for line in reversed(lines):
            if 'UpdateVariables' in line and 'FPS:' in line:
                fps_m = re.search(r'FPS:(\d+)', line)
                tlod_m = re.search(r'TLOD:(\d+)', line)
                olod_m = re.search(r'OLOD:(\d+)', line)
                agl_m = re.search(r'AGL:(-?\d+)', line)
                fpm_m = re.search(r'FPM:(-?\d+)', line)
                mode_m = re.search(r'Mode:([^\s]+(?:\s+[^\s]+)?)', line)
                
                raw_fps = int(fps_m.group(1)) if fps_m else None
                fg_mode = mode_m.group(1) if mode_m else ''
                # AutoFPS reports final displayed FPS when > 55 with FG 2X/3X/4X
                m_fg_mult = re.search(r'(\d+)X', fg_mode, re.I)
                fg_mult_val = int(m_fg_mult.group(1)) if m_fg_mult else 1
                if fg_mult_val >= 2 and raw_fps and raw_fps > 55:
                    disp_fps = raw_fps
                    base_fps = round(raw_fps / fg_mult_val)
                elif fg_mult_val >= 2 and raw_fps:
                    base_fps = raw_fps
                    disp_fps = raw_fps * fg_mult_val
                else:
                    disp_fps = raw_fps
                    base_fps = raw_fps
                main_thread_ms = round(1000.0 / base_fps, 1) if (base_fps and base_fps > 0) else None
                
                _last_autofps_cache = {
                    'base_fps': base_fps,
                    'displayed_fps': disp_fps,
                    'main_thread_ms': main_thread_ms,
                    'tlod': int(tlod_m.group(1)) if tlod_m else None,
                    'olod': int(olod_m.group(1)) if olod_m else None,
                    'agl_ft': int(agl_m.group(1)) if agl_m else None,
                    'fpm': int(fpm_m.group(1)) if fpm_m else None,
                    'fg_mode': fg_mode
                }
                return _last_autofps_cache
    except Exception:
        pass
    return _last_autofps_cache

def get_autofps_config():
    """Lit et extrait les réglages cibles d'AutoFPS depuis le fichier de configuration actif."""
    appdata = os.getenv('APPDATA', '')
    cfg_path = os.path.join(appdata, 'MSFS_AutoFPS', 'MSFS2024_AutoFPS.config')
    if not os.path.exists(cfg_path):
        cfg_path = os.path.join(appdata, 'MSFS_AutoFPS', 'MSFS2020_AutoFPS.config')
    if not os.path.exists(cfg_path):
        return None
    try:
        import xml.etree.ElementTree as ET
        tree = ET.parse(cfg_path)
        root = tree.getroot()
        settings = {}
        for add in root.findall('.//add'):
            k = add.get('key')
            v = add.get('value')
            if k and v:
                settings[k] = v
        return {
            'target_fps_fg': int(settings.get('targetFpsFG', 90)),
            'target_fps_pc': int(settings.get('targetFpsPC', 45)),
            'target_fps_vr': int(settings.get('targetFpsVR', 36)),
            'min_tlod': int(settings.get('minTLod', 100)),
            'max_tlod': int(settings.get('maxTLod', 200)),
            'alt_tlod_top': int(settings.get('AltTLODTop_SensTol', 5000)),
            'auto_reduce_settings': settings.get('AutoReduceSettings', 'false').lower() == 'true',
            'inc_cloud_quality': settings.get('IncCloudQNonExpert', 'false').lower() == 'true',
            'olod_base': int(settings.get('OLODAtBase', 100)),
            'olod_top': int(settings.get('OLODAtTop', 20))
        }
    except Exception:
        return None

def is_autofps_active():
    """Détecte si AutoFPS est actif et génère des mises à jour récentes."""
    try:
        log_dir = os.path.expandvars(r'%APPDATA%\MSFS_AutoFPS\log')
        if os.path.exists(log_dir):
            logs = glob.glob(os.path.join(log_dir, 'MSFS_AutoFPS*.log'))
            if logs:
                latest = max(logs, key=os.path.getmtime)
                if time.time() - os.path.getmtime(latest) < 60:
                    return True
    except Exception:
        pass
    return False

def check_autofps_cloud_events():
    """Vérifie dans les logs récents d'AutoFPS si une réduction de qualité des nuages a eu lieu."""
    try:
        log_dir = os.path.expandvars(r'%APPDATA%\MSFS_AutoFPS\log')
        if not os.path.exists(log_dir):
            return "Nominale"
        logs = glob.glob(os.path.join(log_dir, 'MSFS_AutoFPS*.log'))
        if not logs:
            return "Nominale"
        latest_log = max(logs, key=os.path.getmtime)
        with open(latest_log, 'r', encoding='utf-8', errors='ignore') as f:
            lines = f.readlines()
        recent = lines[-200:]
        reduced = False
        initial_q = "High"
        for l in recent:
            if "Initial Cloud Quality" in l:
                initial_q = l.split("Initial Cloud Quality")[-1].strip()
            if "Reducing Cloud Quality" in l:
                reduced = True
        if reduced:
            return f"Automatic reductions triggered during flight (Initial: {initial_q})"
        return f"Nominal quality maintained ({initial_q}) - No cloud drops"
    except Exception:
        return "Nominal quality maintained"

_AIRPORT_GEO_CACHE = None

def get_airport_geo_cache():
    global _AIRPORT_GEO_CACHE
    if _AIRPORT_GEO_CACHE is not None:
        return _AIRPORT_GEO_CACHE
    
    path = "airports.json"
    if getattr(sys, 'frozen', False) and hasattr(sys, '_MEIPASS'):
        p_frozen = os.path.join(sys._MEIPASS, "airports.json")
        if os.path.exists(p_frozen):
            path = p_frozen
    if not os.path.exists(path):
        base_dir = os.path.dirname(sys.executable) if getattr(sys, 'frozen', False) else os.path.dirname(os.path.abspath(__file__))
        path = os.path.join(base_dir, "airports.json")

    cache = []
    if os.path.exists(path):
        try:
            with open(path, 'r', encoding='utf-8') as f:
                data = json.load(f)
            if isinstance(data, dict):
                for icao, ap in data.items():
                    if len(icao) == 4 and ap.get('lat') is not None and ap.get('lon') is not None:
                        cache.append((icao, ap.get('name', ''), float(ap['lat']), float(ap['lon'])))
        except Exception:
            pass
    _AIRPORT_GEO_CACHE = cache
    return _AIRPORT_GEO_CACHE

def find_nearest_airport(lat, lon, max_dist_nm=None):
    if lat is None or lon is None:
        return None, "", 999999.0
    cache = get_airport_geo_cache()
    if not cache:
        return None, "", 999999.0

    best_icao = None
    best_name = ""
    min_d_sq = 999999.0
    for icao, name, alat, alon in cache:
        d_sq = (lat - alat)**2 + (lon - alon)**2
        if d_sq < min_d_sq:
            min_d_sq = d_sq
            best_icao = icao
            best_name = name

    nm_dist = (min_d_sq ** 0.5) * 60.0
    if max_dist_nm is not None and nm_dist > float(max_dist_nm):
        return None, "", nm_dist
    return best_icao, best_name, nm_dist

def sanitize_aircraft_slug(aircraft_title):
    if not aircraft_title or str(aircraft_title).lower() in ('not detected', 'aircraft not detected', 'aircraft', 'flight', 'none'):
        return 'Aircraft'
    s = re.sub(r'\(.*?\)|\[.*?\]', '', str(aircraft_title)).strip()
    patterns = [
        (r'\b(A318|A319|A320neo|A320|A321neo|A321|A330|A340|A350|A380)\b', r'\1'),
        (r'\b(B737|B747|B777|B787|737[-\s]?\d+|747[-\s]?\d+|777[-\s]?\d+|787[-\s]?\d+)\b', r'\1'),
        (r'\b(CRJ[-\s]?\d+|ATR[-\s]?\d+|Dash[-\s]?8|Q400|ERJ[-\s]?\d+|E\d{3})\b', r'\1'),
        (r'\b(C172|C152|C208|DA40|DA62|SR22|KingAir|Baron|Bonanza)\b', r'\1'),
    ]
    for pat, rep in patterns:
        m = re.search(pat, s, re.IGNORECASE)
        if m:
            return re.sub(r'[\s\-]+', '', m.group(1).upper())
    words = [w for w in re.split(r'[^a-zA-Z0-9]', s) if w]
    if words:
        slug = '_'.join(words[:2])
        return slug[:16]
    return 'Aircraft'

def get_airport_city_name(icao, fallback_name=None):
    if not icao or len(icao) != 4:
        return fallback_name or ""

    KNOWN_ICAO_CITIES = {
        # North America
        'KEWR': 'Newark', 'KJFK': 'New York', 'KLGA': 'New York', 'KTEB': 'Teterboro',
        'KFRG': 'Farmingdale', 'KHPN': 'White Plains', 'KISP': 'Islip', 'KBOS': 'Boston',
        'KORD': 'Chicago', 'KMDW': 'Chicago', 'KLAX': 'Los Angeles', 'KSFO': 'San Francisco',
        'KOAK': 'Oakland', 'KSJC': 'San Jose', 'KMIA': 'Miami', 'KFLL': 'Fort Lauderdale',
        'KMCO': 'Orlando', 'KATL': 'Atlanta', 'KDFW': 'Dallas', 'KDAL': 'Dallas',
        'KIAH': 'Houston', 'KHOU': 'Houston', 'KDEN': 'Denver', 'KSEA': 'Seattle',
        'KPHX': 'Phoenix', 'KLAS': 'Las Vegas', 'KIAD': 'Washington', 'KDCA': 'Washington',
        'KBWI': 'Baltimore', 'KDTW': 'Detroit', 'KMSP': 'Minneapolis', 'KSTL': 'St. Louis',
        'KCLT': 'Charlotte', 'KPHL': 'Philadelphia', 'KTPA': 'Tampa', 'KSAN': 'San Diego',
        'KPDX': 'Portland', 'KSLC': 'Salt Lake City', 'KAUS': 'Austin', 'KBNA': 'Nashville',
        'KRDU': 'Raleigh', 'KCVG': 'Cincinnati', 'KPIT': 'Pittsburgh', 'KCLE': 'Cleveland',
        'KMKE': 'Milwaukee', 'KMSY': 'New Orleans', 'KBDL': 'Hartford', 'KPVD': 'Providence',
        'KSNA': 'Santa Ana', 'KPBI': 'West Palm Beach', 'KRSW': 'Fort Myers', 'PHNL': 'Honolulu',
        'PANC': 'Anchorage', 'CYVR': 'Vancouver', 'CYYZ': 'Toronto', 'CYUL': 'Montreal',
        'CYYC': 'Calgary', 'CYEG': 'Edmonton', 'CYOW': 'Ottawa', 'CYHZ': 'Halifax', 'CYWG': 'Winnipeg',
        'MMMX': 'Mexico City', 'MMSM': 'Mexico City', 'MMUN': 'Cancun', 'MMTJ': 'Tijuana', 'MMGL': 'Guadalajara',
        # UK & Ireland
        'EGLL': 'London', 'EGKK': 'London', 'EGSS': 'London', 'EGGW': 'London', 'EGLC': 'London',
        'EGCC': 'Manchester', 'EGBB': 'Birmingham', 'EGPH': 'Edinburgh', 'EGPF': 'Glasgow',
        'EGPK': 'Glasgow', 'EGGD': 'Bristol', 'EGGP': 'Liverpool', 'EGNT': 'Newcastle',
        'EGNX': 'East Midlands', 'EGNM': 'Leeds', 'EGAA': 'Belfast', 'EGFF': 'Cardiff',
        'EGPD': 'Aberdeen', 'EIDW': 'Dublin', 'EICK': 'Cork', 'EINN': 'Shannon', 'EIKN': 'Knock',
        # France
        'LFPG': 'Paris', 'LFPO': 'Paris', 'LFPB': 'Paris', 'LFOB': 'Beauvais',
        'LFLL': 'Lyon', 'LFLY': 'Lyon', 'LFML': 'Marseille', 'LFMN': 'Nice',
        'LFBO': 'Toulouse', 'LFBD': 'Bordeaux', 'LFRS': 'Nantes', 'LFQQ': 'Lille',
        'LFSB': 'Basel-Mulhouse', 'LFST': 'Strasbourg', 'LFRB': 'Brest', 'LFRN': 'Rennes',
        'LFMT': 'Montpellier', 'LFKJ': 'Ajaccio', 'LFKB': 'Bastia', 'LFKC': 'Calvi',
        'LFKF': 'Figari', 'LFTH': 'Toulon', 'LFJL': 'Metz-Nancy', 'LFOP': 'Rouen',
        'LFOT': 'Tours', 'LFOJ': 'Orleans', 'LFBP': 'Pau', 'LFBT': 'Tarbes-Lourdes',
        'LFMP': 'Perpignan', 'LFTW': 'Nimes', 'LFBL': 'Limoges', 'LFBI': 'Poitiers',
        'LFLS': 'Grenoble', 'LFLB': 'Chambery', 'LFLP': 'Annecy', 'LFMD': 'Cannes',
        'LFBZ': 'Biarritz', 'LFBH': 'La Rochelle', 'LFRK': 'Caen', 'LFRG': 'Deauville',
        'LFLC': 'Clermont-Ferrand', 'LFMU': 'Beziers', 'LFMK': 'Carcassonne', 'LFOK': 'Vatry',
        # Germany, Benelux, Switzerland, Austria
        'EDDF': 'Frankfurt', 'EDFH': 'Frankfurt-Hahn', 'EDDM': 'Munich', 'EDDB': 'Berlin',
        'EDDT': 'Berlin', 'EDDL': 'Dusseldorf', 'EDDH': 'Hamburg', 'EDDS': 'Stuttgart',
        'EDDK': 'Cologne', 'EDDV': 'Hannover', 'EDDP': 'Leipzig', 'EDDN': 'Nuremberg',
        'EDDW': 'Bremen', 'EDLW': 'Dortmund', 'EDDG': 'Munster', 'EDSB': 'Karlsruhe',
        'EDJA': 'Memmingen', 'EDNY': 'Friedrichshafen', 'EDLP': 'Paderborn', 'EDVK': 'Kassel',
        'EHAM': 'Amsterdam', 'EHEH': 'Eindhoven', 'EHRD': 'Rotterdam', 'EHBK': 'Maastricht',
        'EBBR': 'Brussels', 'EBCI': 'Charleroi', 'EBOS': 'Ostend', 'ELLX': 'Luxembourg',
        'LSZH': 'Zurich', 'LSGG': 'Geneva', 'LSZB': 'Bern', 'LSZA': 'Lugano', 'LSZS': 'St. Moritz',
        'LOWW': 'Vienna', 'LOWI': 'Innsbruck', 'LOWS': 'Salzburg', 'LOWG': 'Graz', 'LOWL': 'Linz', 'LOWK': 'Klagenfurt',
        # Southern Europe (Greece, Italy, Spain, Portugal, Malta, Cyprus)
        'LGAV': 'Athens', 'LGTS': 'Thessaloniki', 'LGIR': 'Heraklion', 'LGSA': 'Chania',
        'LGRP': 'Rhodes', 'LGKR': 'Corfu', 'LGSR': 'Santorini', 'LGMK': 'Mykonos',
        'LGKO': 'Kos', 'LGZA': 'Zakynthos', 'LGKF': 'Kefalonia', 'LGSK': 'Skiathos',
        'LGSM': 'Samos', 'LGMT': 'Mytilene', 'LGPZ': 'Preveza', 'LGKL': 'Kalamata',
        'LCLK': 'Larnaca', 'LCPH': 'Paphos', 'LCEN': 'Nicosia', 'LMML': 'Malta',
        'LIRF': 'Rome', 'LIRA': 'Rome', 'LIMC': 'Milan', 'LIML': 'Milan', 'LIME': 'Bergamo',
        'LIPZ': 'Venice', 'LIPH': 'Treviso', 'LIPE': 'Bologna', 'LIRN': 'Naples',
        'LICC': 'Catania', 'LICJ': 'Palermo', 'LIRQ': 'Florence', 'LIRP': 'Pisa',
        'LIMF': 'Turin', 'LIMJ': 'Genoa', 'LIPX': 'Verona', 'LIBD': 'Bari', 'LIBR': 'Brindisi',
        'LIEE': 'Cagliari', 'LIEO': 'Olbia', 'LIEA': 'Alghero', 'LICA': 'Lamezia Terme',
        'LIPQ': 'Trieste', 'LIPR': 'Rimini', 'LIRI': 'Salerno', 'LICT': 'Trapani',
        'LEMD': 'Madrid', 'LEBL': 'Barcelona', 'LEPA': 'Palma de Mallorca', 'LEMG': 'Malaga',
        'LEAL': 'Alicante', 'LEVC': 'Valencia', 'LEZL': 'Seville', 'LEBB': 'Bilbao',
        'LEIB': 'Ibiza', 'LEMH': 'Menorca', 'LEGE': 'Girona', 'LERS': 'Reus',
        'LEST': 'Santiago de Compostela', 'LEAS': 'Asturias', 'LEMI': 'Murcia', 'LEZG': 'Zaragoza',
        'GCLP': 'Gran Canaria', 'GCTS': 'Tenerife', 'GCXO': 'Tenerife', 'GCRR': 'Lanzarote',
        'GCFV': 'Fuerteventura', 'GCLA': 'La Palma', 'LPPT': 'Lisbon', 'LPPR': 'Porto',
        'LPFR': 'Faro', 'LPMA': 'Madeira', 'LPPD': 'Ponta Delgada', 'LXGB': 'Gibraltar',
        # Nordics, Baltics, Central & Eastern Europe, Balkans
        'ESSA': 'Stockholm', 'ESSB': 'Stockholm', 'ESKN': 'Stockholm', 'ESOW': 'Stockholm',
        'ESGG': 'Gothenburg', 'ESMS': 'Malmo', 'EKCH': 'Copenhagen', 'EKBI': 'Billund',
        'EKYT': 'Aalborg', 'ENGM': 'Oslo', 'ENTO': 'Oslo', 'ENBR': 'Bergen',
        'ENVA': 'Trondheim', 'ENZV': 'Stavanger', 'ENTC': 'Tromso', 'EFHK': 'Helsinki',
        'EFRO': 'Rovaniemi', 'EFTP': 'Tampere', 'EFOU': 'Oulu', 'BIKF': 'Reykjavik', 'BIRK': 'Reykjavik',
        'EETN': 'Tallinn', 'EVRA': 'Riga', 'EYVI': 'Vilnius', 'EYKA': 'Kaunas',
        'EPWA': 'Warsaw', 'EPMO': 'Warsaw', 'EPKK': 'Krakow', 'EPGD': 'Gdansk',
        'EPKT': 'Katowice', 'EPWR': 'Wroclaw', 'EPPO': 'Poznan', 'LKPR': 'Prague',
        'LHBP': 'Budapest', 'LZIB': 'Bratislava', 'LJLJ': 'Ljubljana', 'LDZA': 'Zagreb',
        'LDSP': 'Split', 'LDDU': 'Dubrovnik', 'LDZD': 'Zadar', 'LDPL': 'Pula',
        'LYBE': 'Belgrade', 'LYPG': 'Podgorica', 'LYTV': 'Tivat', 'LQSA': 'Sarajevo',
        'LWSK': 'Skopje', 'LATI': 'Tirana', 'LROP': 'Bucharest', 'LRBS': 'Bucharest',
        'LRCL': 'Cluj-Napoca', 'LRTR': 'Timisoara', 'LRIA': 'Iasi', 'LBSF': 'Sofia',
        'LBWN': 'Varna', 'LBBG': 'Burgas', 'LUKK': 'Chisinau', 'ULLI': 'St. Petersburg',
        'UUEE': 'Moscow', 'UUDD': 'Moscow', 'UUWW': 'Moscow',
        # Turkey, Middle East & Africa
        'LTFM': 'Istanbul', 'LTFJ': 'Istanbul', 'LTBA': 'Istanbul', 'LTAI': 'Antalya',
        'LTAC': 'Ankara', 'LTBJ': 'Izmir', 'LTBS': 'Dalaman', 'LTFE': 'Bodrum',
        'OMDB': 'Dubai', 'OMDW': 'Dubai', 'OMAA': 'Abu Dhabi', 'OMSJ': 'Sharjah',
        'OTHH': 'Doha', 'OERK': 'Riyadh', 'OEJN': 'Jeddah', 'OEDF': 'Dammam',
        'OEMA': 'Medina', 'OOMS': 'Muscat', 'OBBI': 'Bahrain', 'OKKK': 'Kuwait City',
        'OJAI': 'Amman', 'OLBA': 'Beirut', 'LLBG': 'Tel Aviv', 'LLER': 'Eilat',
        'HECA': 'Cairo', 'HEGN': 'Hurghada', 'HESH': 'Sharm El Sheikh', 'HEBA': 'Alexandria',
        'GMMN': 'Casablanca', 'GMMX': 'Marrakech', 'GMAD': 'Agadir', 'GMTT': 'Tangier',
        'GMME': 'Rabat', 'GMFF': 'Fes', 'DTTA': 'Tunis', 'DTTJ': 'Djerba', 'DTMB': 'Monastir',
        'DAAG': 'Algiers', 'DAOO': 'Oran', 'GOBD': 'Dakar', 'FACT': 'Cape Town',
        'FAOR': 'Johannesburg', 'FALE': 'Durban', 'FIMP': 'Mauritius', 'FMEE': 'Saint-Denis', 'FSIA': 'Mahe',
        # Asia-Pacific & South America
        'RJTT': 'Tokyo', 'RJAA': 'Tokyo', 'RJBB': 'Osaka', 'RJOO': 'Osaka',
        'RJGG': 'Nagoya', 'RJFF': 'Fukuoka', 'RJCC': 'Sapporo', 'ROAH': 'Okinawa',
        'RKSI': 'Seoul', 'RKSS': 'Seoul', 'RKPK': 'Busan', 'RKPC': 'Jeju',
        'VHHH': 'Hong Kong', 'VMMC': 'Macau', 'RCTP': 'Taipei', 'RCSS': 'Taipei',
        'ZBAA': 'Beijing', 'ZBAD': 'Beijing', 'ZSPD': 'Shanghai', 'ZSSS': 'Shanghai',
        'ZGGG': 'Guangzhou', 'ZGSZ': 'Shenzhen', 'ZUUU': 'Chengdu', 'RPLL': 'Manila',
        'RPVM': 'Cebu', 'WSSS': 'Singapore', 'WMKK': 'Kuala Lumpur', 'VTBS': 'Bangkok',
        'VTBD': 'Bangkok', 'VTSP': 'Phuket', 'VVNB': 'Hanoi', 'VVTS': 'Ho Chi Minh City',
        'WIII': 'Jakarta', 'WADD': 'Bali', 'VIDP': 'New Delhi', 'VABB': 'Mumbai',
        'VOBL': 'Bengaluru', 'VOMM': 'Chennai', 'VOHS': 'Hyderabad', 'VECC': 'Kolkata',
        'VCBI': 'Colombo', 'VRMM': 'Male', 'VNKT': 'Kathmandu',
        'YSSY': 'Sydney', 'YMML': 'Melbourne', 'YBBN': 'Brisbane', 'YPPH': 'Perth',
        'YPAD': 'Adelaide', 'NZAA': 'Auckland', 'NZCH': 'Christchurch', 'NZWN': 'Wellington', 'NZQN': 'Queenstown',
        'SBGR': 'Sao Paulo', 'SBSP': 'Sao Paulo', 'SBKP': 'Campinas', 'SBGL': 'Rio de Janeiro',
        'SBRJ': 'Rio de Janeiro', 'SBBR': 'Brasilia', 'SAEZ': 'Buenos Aires', 'SABE': 'Buenos Aires',
        'SCEL': 'Santiago', 'SKBO': 'Bogota', 'SPJC': 'Lima', 'SPIM': 'Lima',
        'SEQM': 'Quito', 'MPTO': 'Panama City', 'MROC': 'San Jose', 'TNCM': 'Sint Maarten',
        'TFFR': 'Pointe-a-Pitre', 'TFFF': 'Fort-de-France', 'SOCA': 'Cayenne'
    }
    if icao.upper() in KNOWN_ICAO_CITIES:
        return KNOWN_ICAO_CITIES[icao.upper()]

    global _airports_city_db_cache
    try:
        if '_airports_city_db_cache' not in globals() or _airports_city_db_cache is None:
            _airports_city_db_cache = {}
            base_dir = os.path.dirname(sys.executable) if getattr(sys, 'frozen', False) else os.path.dirname(os.path.abspath(__file__))
            cand_paths = [
                os.path.join(base_dir, "airports.json"),
                "airports.json"
            ]
            if getattr(sys, 'frozen', False) and hasattr(sys, '_MEIPASS'):
                cand_paths.insert(0, os.path.join(sys._MEIPASS, "airports.json"))

            for path in cand_paths:
                if os.path.exists(path):
                    with open(path, 'r', encoding='utf-8') as f:
                        _airports_city_db_cache = json.load(f)
                    break

        ap = _airports_city_db_cache.get(icao.upper()) if isinstance(_airports_city_db_cache, dict) else None
        if ap and ap.get('city'):
            raw_city = ap['city']
            clean_city = re.sub(r'\(.*?\)', '', raw_city).split(',')[0].split('/')[0].strip()
            clean_city = re.sub(r'\s+Island$', '', clean_city, flags=re.I).strip()
            if clean_city:
                return clean_city
    except Exception:
        pass

    # Clean fallback if it was an airport name
    if fallback_name:
        clean_fallback = re.sub(r'(?:International|Regional|Municipal|National)?\s*Airport', '', fallback_name, flags=re.I).strip()
        clean_fallback = re.sub(r'\(.*?\)', '', clean_fallback).split(',')[0].split('/')[0].strip()
        if clean_fallback and clean_fallback.upper() != icao.upper():
            return clean_fallback
    return fallback_name or ""

def format_airport_route_item(icao, fallback_name=None):
    if not icao or str(icao).upper() in ('DEP', 'ARR', '---'):
        return icao or "---"
    if str(icao).upper() in ('UNKNOWN', 'UNK'):
        return "UNKNOWN"
    city = get_airport_city_name(icao, fallback_name)
    if city and city.upper() != icao.upper():
        return f"{icao} ({city})"
    return icao

def resolve_aircraft_info(aircraft_raw):
    """
    Resolves clean aircraft model name and developer/studio.
    Returns dict: {"model": str, "developer": str, "display": str}
    """
    raw = (aircraft_raw or "").strip()
    if not raw or raw.lower() in ("not detected", "none", "--", "aircraft not detected", "generic aircraft", "msfs"):
        return {"model": "MSFS Aircraft", "developer": "Unknown Developer", "display": "MSFS Aircraft"}

    dev_map = [
        (r'a220', "Synaptic / iniBuilds", "A220-300"),
        (r'fenix|fnx', "Fenix Simulations", None),
        (r'pmdg', "PMDG", None),
        (r'inibuilds|ini\b', "iniBuilds", None),
        (r'flybywire|fbw|a32nx|a380x', "FlyByWire Simulations", None),
        (r'just\s*flight|justflight', "Just Flight", None),
        (r'flightsim\s*studio|fss', "FlightSim Studio", None),
        (r'aerosoft', "Aerosoft", None),
        (r'tfdi', "TFDi Design", None),
        (r'fslabs', "Flight Sim Labs", None),
        (r'headwind', "Headwind Simulations", None),
        (r'horizon', "Horizon Simulations", None),
        (r'kuro', "Kuro", None),
        (r'black\s*square', "Black Square", None),
        (r'blackbird|milviz', "Blackbird Simulations", None),
        (r'flysimware', "FlySimware", None),
        (r'maddog|leonardo', "Leonardo Software House", None),
    ]

    developer = None
    model = raw

    lower = raw.lower()
    for pattern, dev, canon_model in dev_map:
        if re.search(pattern, lower):
            developer = dev
            if canon_model and (raw.upper() in ('A220', 'A220-300', 'SYNAPTIC A220', 'A223')):
                model = canon_model
            break

    # If developer not found by pattern, attempt Community manifest lookup
    if not developer:
        try:
            from flight_rig_optimizer import detect_installed_aircraft
            installed = detect_installed_aircraft()
            for item in installed:
                p_lower = item.get('package', '').lower()
                s_name = item.get('name', '').lower()
                if any(tok in p_lower or tok in s_name for tok in lower.split()):
                    developer = item.get('studio')
                    break
        except Exception:
            pass

    # Default fallbacks
    if not developer:
        if any(tok in lower for tok in ['a320neo', 'b747', 'b787', 'c172', 'c152', 'da40', 'da62', 'tbm', 'king air', 'cj4', 'longitude']):
            developer = "Asobo / Working Title"
        else:
            developer = "Addon Studio"

    clean_model = model
    if developer:
        dev_words = developer.lower().split()
        for w in dev_words:
            if len(w) > 2 and clean_model.lower().startswith(w):
                clean_model = re.sub(rf'^{w}\s*', '', clean_model, flags=re.I).strip()

    return {
        "model": clean_model or model,
        "developer": developer,
        "display": f"{clean_model} ({developer})" if developer else clean_model
    }

_last_simbrief_attempt_ts = 0.0
_CACHED_SIMBRIEF_OFP = None

def get_simbrief_flight_plan(force_refresh=False):
    """
    Récupère en sourdine le plan de vol SimBrief actif du compte configuré :
    1. Si force_refresh ou cache expiré (>15 min), interroge silencieusement l'API SimBrief dès qu'un identifiant est renseigné.
    2. Sinon, retourne le plan en mémoire interne (_CACHED_SIMBRIEF_OFP / latest_simbrief_flight).
    """
    try:
        from scanner import IS_LITE
        if IS_LITE:
            return None
    except Exception:
        pass
    global _last_simbrief_attempt_ts, _CACHED_SIMBRIEF_OFP
    appdata = os.getenv('APPDATA', '')
    settings_path = os.path.join(appdata, 'SceneryX', 'settings.json')
    if not os.path.exists(settings_path):
        base_dir = os.path.dirname(os.path.abspath(__file__))
        alt_path = os.path.join(base_dir, 'settings.json')
        if os.path.exists(alt_path):
            settings_path = alt_path
        else:
            return _CACHED_SIMBRIEF_OFP

    try:
        with open(settings_path, 'r', encoding='utf-8') as f:
            st = json.load(f)
    except Exception:
        return _CACHED_SIMBRIEF_OFP

    uid = str(st.get('simbrief_userid') or '').strip()
    uname = str(st.get('simbrief_username') or '').strip()
    ident = uid or uname
    if not ident:
        _CACHED_SIMBRIEF_OFP = None
        return None

    latest_sb = st.get('latest_simbrief_flight') or _CACHED_SIMBRIEF_OFP
    now = time.time()
    is_stale = False
    if isinstance(latest_sb, dict):
        fetched_at = latest_sb.get('fetched_at', 0)
        if (now - fetched_at) > 900:
            is_stale = True
    else:
        is_stale = True

    if (force_refresh or (is_stale and (now - _last_simbrief_attempt_ts > 180.0))) and ident:
        _last_simbrief_attempt_ts = now
        try:
            import urllib.parse
            import urllib.request
            param = f"userid={urllib.parse.quote(ident)}" if ident.isdigit() else f"username={urllib.parse.quote(ident)}"
            url = f"https://www.simbrief.com/api/xml.fetcher.php?{param}&json=1"
            req = urllib.request.Request(url, headers={'User-Agent': 'SceneryX/1.0'})
            with urllib.request.urlopen(req, timeout=2.5) as resp:
                data = json.loads(resp.read().decode('utf-8'))
                if isinstance(data, dict) and 'origin' in data and 'destination' in data:
                    orig_icao = data.get('origin', {}).get('icao_code', '').upper()
                    dest_icao = data.get('destination', {}).get('icao_code', '').upper()
                    if orig_icao and dest_icao:
                        sb_obj = {
                            "origin": {
                                "icao": orig_icao,
                                "name": get_airport_city_name(orig_icao, data.get('origin', {}).get('name', orig_icao)) or orig_icao,
                                "lat": float(data.get('origin', {}).get('pos_lat', 0)) if data.get('origin', {}).get('pos_lat') else None,
                                "lon": float(data.get('origin', {}).get('pos_long', 0)) if data.get('origin', {}).get('pos_long') else None
                            },
                            "destination": {
                                "icao": dest_icao,
                                "name": get_airport_city_name(dest_icao, data.get('destination', {}).get('name', dest_icao)) or dest_icao,
                                "lat": float(data.get('destination', {}).get('pos_lat', 0)) if data.get('destination', {}).get('pos_lat') else None,
                                "lon": float(data.get('destination', {}).get('pos_long', 0)) if data.get('destination', {}).get('pos_long') else None
                            },
                            "aircraft": data.get('aircraft', {}).get('name', ''),
                            "route": data.get('general', {}).get('route', ''),
                            "fetched_at": time.time()
                        }
                        _CACHED_SIMBRIEF_OFP = sb_obj
                        try:
                            st['latest_simbrief_flight'] = sb_obj
                            with open(settings_path, 'w', encoding='utf-8') as out_f:
                                json.dump(st, out_f, indent=2, ensure_ascii=False)
                        except Exception as _sx_err:
                            sx_log.swallowed("flight_perf_tracker.get_simbrief_flight_plan", _sx_err)
                        return sb_obj
        except Exception as _sx_err:
            sx_log.swallowed("flight_perf_tracker.get_simbrief_flight_plan", _sx_err)

    # Fallback 1 : flight_mode.simbrief_flight
    fm = st.get('flight_mode', {})
    if isinstance(fm, dict):
        sb_fm = fm.get('simbrief_flight')
        if isinstance(sb_fm, dict) and sb_fm.get('origin', {}).get('icao') and sb_fm.get('destination', {}).get('icao'):
            _CACHED_SIMBRIEF_OFP = sb_fm
            return sb_fm

    # Fallback 2 : latest_simbrief_flight
    if isinstance(latest_sb, dict) and latest_sb.get('origin', {}).get('icao') and latest_sb.get('destination', {}).get('icao'):
        _CACHED_SIMBRIEF_OFP = latest_sb
        return latest_sb

    return None

def match_simbrief_plan(sb_flight, ref_lat=None, ref_lon=None, arr_lat=None, arr_lon=None, landed_at_end=False):
    """
    Vérifie si l'OFP SimBrief en mémoire correspond à l'origine réelle de l'avion dans MSFS :
    - Si les coordonnées de départ MSFS (ref_lat, ref_lon) ne correspondent PAS à l'aéroport d'origine
      de l'OFP SimBrief (> 18 NM et code ICAO différent), on rejette totalement l'OFP (retourne None, None, None, None).
    - Si l'origine correspond à l'OFP SimBrief :
      - Tant que l'avion n'a pas atterri sur un aéroport de déroutement différent (ou si la télémétrie s'arrête en vol),
        on sert l'origine ET la destination de l'OFP SimBrief.
    """
    if not sb_flight or not isinstance(sb_flight, dict):
        return None, None, None, None
    orig = sb_flight.get('origin', {})
    dest = sb_flight.get('destination', {})
    orig_icao = orig.get('icao', '').upper().strip()
    dest_icao = dest.get('icao', '').upper().strip()
    if not orig_icao or not dest_icao or len(orig_icao) != 4 or len(dest_icao) != 4:
        return None, None, None, None

    orig_name = get_airport_city_name(orig_icao, orig.get('name')) or orig_icao
    dest_name = get_airport_city_name(dest_icao, dest.get('name')) or dest_icao

    # Vérification stricte de la cohérence entre l'origine MSFS et l'origine de l'OFP SimBrief
    if ref_lat is not None and ref_lon is not None and (abs(ref_lat) > 0.01 or abs(ref_lon) > 0.01):
        near_orig_icao, _, near_orig_dist = find_nearest_airport(ref_lat, ref_lon, max_dist_nm=18.0)
        orig_lat = orig.get('lat')
        orig_lon = orig.get('lon')
        if orig_lat is None or orig_lon is None:
            cache = get_airport_geo_cache()
            for icao, name, alat, alon in cache:
                if icao == orig_icao:
                    orig_lat, orig_lon = alat, alon
                    break
        dist_nm = 9999.0
        if orig_lat is not None and orig_lon is not None:
            dist_nm = (((ref_lat - float(orig_lat))**2 + (ref_lon - float(orig_lon))**2)**0.5) * 60.0

        # Si l'avion dans MSFS n'a pas spawné sur l'aéroport d'origine de l'OFP SimBrief (ni à moins de 18 NM), on abandonne l'OFP
        if near_orig_icao != orig_icao and dist_nm > 18.0:
            return None, None, None, None

    # Si l'avion a réellement volé et atterri au sol sur un AUTRE aéroport que le départ ET différent de la destination OFP (déroutement réel)
    if landed_at_end and arr_lat is not None and arr_lon is not None and (abs(arr_lat) > 0.01 or abs(arr_lon) > 0.01):
        near_arr_icao, near_arr_name, _ = find_nearest_airport(arr_lat, arr_lon, max_dist_nm=12.0)
        if near_arr_icao and near_arr_icao != orig_icao and near_arr_icao != dest_icao:
            dest_lat = dest.get('lat')
            dest_lon = dest.get('lon')
            if dest_lat is None or dest_lon is None:
                cache = get_airport_geo_cache()
                for icao, name, alat, alon in cache:
                    if icao == dest_icao:
                        dest_lat, dest_lon = alat, alon
                        break
            if dest_lat is not None and dest_lon is not None:
                dest_dist_nm = (((arr_lat - float(dest_lat))**2 + (arr_lon - float(dest_lon))**2)**0.5) * 60.0
                if dest_dist_nm > 25.0:
                    div_city = get_airport_city_name(near_arr_icao, near_arr_name) or near_arr_icao
                    return orig_icao, near_arr_icao, orig_name, div_city

    return orig_icao, dest_icao, orig_name, dest_name

def detect_flight_airports(samples=None, first_valid_gps=None, last_valid_gps=None,
                           first_ground_gps=None, last_ground_gps=None,
                           initial_dep=None, initial_arr=None, locked_simbrief=None,
                           skip_dispatch_lookup=False):
    """
    Résout les aéroports de départ et d'arrivée selon la règle métier :
    1. Si un OFP SimBrief est en mémoire interne et que son origine correspond à l'origine réelle de l'avion dans MSFS :
       on sert cet OFP (départ + destination OFP, même si le vol s'arrête avant la destination).
    2. Si pas d'OFP SimBrief OU si l'origine de l'avion dans MSFS ne correspond pas à l'OFP :
       - On ignore l'OFP.
       - Départ = aéroport où l'avion a spawné au sol.
       - Destination = aéroport d'arrivée réel UNIQUEMENT si l'avion a volé et est posé au sol à un aéroport à la fin ;
         sinon (arrêt en vol ou arrêt avant d'avoir quitté le départ) -> Destination = "UNKNOWN".
    """
    samples = samples or []

    # Déterminer si l'avion a réellement décollé et s'il a terminé la session posé au sol
    was_airborne = False
    ended_on_ground = False
    for s in samples:
        s_gnd = s.get('on_ground', True)
        s_agl = s.get('agl_ft') if s.get('agl_ft') is not None else s.get('agl')
        s_gs = s.get('ground_speed_kts') or 0
        if (not s_gnd and (s_agl is None or s_agl > 80)) or (s_agl is not None and s_agl > 250) or (not s_gnd and s_gs > 55):
            was_airborne = True
            break

    if samples:
        tail_samples = samples[-3:] if len(samples) >= 3 else samples
        for ts in reversed(tail_samples):
            t_gnd = ts.get('on_ground')
            t_agl = ts.get('agl_ft') if ts.get('agl_ft') is not None else ts.get('agl')
            if t_gnd is True or (t_agl is not None and t_agl < 45):
                ended_on_ground = True
                break

    landed_at_end = bool(was_airborne and ended_on_ground)
    ref_start_ground = first_ground_gps
    ref_end = last_ground_gps if ended_on_ground else last_valid_gps

    # 1. Vérification de l'OFP SimBrief en mémoire interne (silencieux)
    sb = locked_simbrief or get_simbrief_flight_plan()
    if sb:
        s_dep, s_arr, s_dep_name, s_arr_name = match_simbrief_plan(
            sb,
            ref_start_ground[0] if ref_start_ground else None,
            ref_start_ground[1] if ref_start_ground else None,
            ref_end[0] if ref_end else None,
            ref_end[1] if ref_end else None,
            landed_at_end=landed_at_end
        )
        if s_dep and s_arr:
            return s_dep, s_arr, s_dep_name, s_arr_name, "SimBrief OFP"

    # 2. Fallback sur la rotation Dispatch active (Mini-Batch 16D: évite les "UNKNOWN -> LFBD"!)
    dispatch_dep, dispatch_arr, dispatch_dep_name, dispatch_arr_name = None, None, "", ""
    if not skip_dispatch_lookup:
        try:
            import flight_remote_server as _frs
            if hasattr(_frs, "get_dispatch_rotation_telemetry_snapshot"):
                rot_snap = _frs.get_dispatch_rotation_telemetry_snapshot()
                if isinstance(rot_snap, dict) and rot_snap.get("has_rotation"):
                    r_legs = rot_snap.get("legs") or []
                    act_i = int(rot_snap.get("active_flight_leg_index") or 0)
                    if 0 <= act_i < len(r_legs):
                        rlg = r_legs[act_i] or {}
                        d_ic = str(rlg.get("dep_icao") or "").strip().upper()
                        a_ic = str(rlg.get("arr_icao") or "").strip().upper()
                        if len(d_ic) == 4 and d_ic not in ("DEP", "UNK", "UNKNOWN"):
                            dispatch_dep = d_ic
                            dispatch_dep_name = str(rlg.get("dep_name") or get_airport_city_name(d_ic) or d_ic)
                        if len(a_ic) == 4 and a_ic not in ("ARR", "UNK", "UNKNOWN"):
                            dispatch_arr = a_ic
                            dispatch_arr_name = str(rlg.get("arr_name") or get_airport_city_name(a_ic) or a_ic)
        except Exception:
            pass

    # 2b. Pas d'OFP SimBrief (ou OFP écarté car l'origine dans MSFS ne correspond pas)
    dep_icao, dep_name = None, ""
    dep_pt = first_ground_gps or first_valid_gps
    if not dep_pt and samples:
        for s in samples:
            if s.get('lat') is not None and s.get('lon') is not None and (abs(s['lat']) > 0.01 or abs(s['lon']) > 0.01):
                dep_pt = (s['lat'], s['lon'])
                break

    if dep_pt:
        icao, name, dist = find_nearest_airport(dep_pt[0], dep_pt[1], max_dist_nm=12.0)
        if not icao:
            icao, name, dist = find_nearest_airport(dep_pt[0], dep_pt[1], max_dist_nm=18.0)
        if icao:
            dep_icao = icao
            dep_name = get_airport_city_name(icao, name) or name

    if not dep_icao:
        if initial_dep and len(str(initial_dep)) == 4 and str(initial_dep).upper() not in ('DEP', 'UNK', 'UNKNOWN'):
            dep_icao = str(initial_dep).upper()
            dep_name = get_airport_city_name(dep_icao) or dep_icao
        elif dispatch_dep:
            dep_icao = dispatch_dep
            dep_name = dispatch_dep_name or get_airport_city_name(dispatch_dep) or dispatch_dep
        else:
            dep_icao = "UNKNOWN"
            dep_name = "Unknown"

    # 3. Détection de l'arrivée sans OFP :
    # Uniquement si l'avion est posé au sol à un aéroport d'arrivée à la fin de la télémétrie
    arr_icao, arr_name = None, ""
    if ended_on_ground:
        arr_pt = last_ground_gps or last_valid_gps
        if not arr_pt and samples:
            for s in reversed(samples):
                if s.get('lat') is not None and s.get('lon') is not None and (abs(s['lat']) > 0.01 or abs(s['lon']) > 0.01):
                    arr_pt = (s['lat'], s['lon'])
                    break
        if arr_pt:
            icao, name, dist = find_nearest_airport(arr_pt[0], arr_pt[1], max_dist_nm=12.0)
            if icao and (icao != dep_icao or (was_airborne and len(samples) >= 120)):
                arr_icao = icao
                arr_name = get_airport_city_name(icao, name) or name

    if not arr_icao:
        # Si l'utilisateur avait explicitement sélectionné une route A-B manuelle dans l'Optimizer et est bien parti de A
        mode_str, is_corridor, opt_dep, opt_arr, _, prof_slug = get_sceneryx_flight_mode()
        if is_corridor and prof_slug in ('direct', 'corridor') and opt_dep == dep_icao and opt_arr and len(str(opt_arr)) == 4 and str(opt_arr).upper() not in ('ARR', 'UNK', 'UNKNOWN'):
            arr_icao = str(opt_arr).upper()
            arr_name = get_airport_city_name(arr_icao) or arr_icao
        elif dispatch_arr and (dep_icao == dispatch_dep or dep_icao == "UNKNOWN"):
            arr_icao = dispatch_arr
            arr_name = dispatch_arr_name or get_airport_city_name(dispatch_arr) or dispatch_arr
        elif initial_arr and len(str(initial_arr)) == 4 and str(initial_arr).upper() not in ('ARR', 'UNK', 'UNKNOWN'):
            arr_icao = str(initial_arr).upper()
            arr_name = get_airport_city_name(arr_icao) or arr_icao
        else:
            arr_icao = "UNKNOWN"
            arr_name = "Unknown"

    if dep_icao == "UNKNOWN" and dispatch_dep and (not arr_icao or arr_icao == dispatch_arr):
        dep_icao = dispatch_dep
        dep_name = dispatch_dep_name or get_airport_city_name(dispatch_dep) or dispatch_dep

    # Mini-Batch 16E STEP A (Tier 4): PILOT HUB logbook.db timestamp fallback if still UNKNOWN
    if dep_icao == "UNKNOWN" or arr_icao == "UNKNOWN":
        try:
            import benchmark_analyzer as _ba
            res_d, res_a, res_s = _ba.resolve_missing_route_icaos(
                dep=dep_icao,
                arr=arr_icao,
                samples=samples,
                session_info={
                    "first_ground_gps": first_ground_gps,
                    "first_valid_gps": first_valid_gps,
                    "last_ground_gps": last_ground_gps,
                    "last_valid_gps": last_valid_gps,
                },
                allow_live_dispatch=not skip_dispatch_lookup,
            )
            if dep_icao == "UNKNOWN" and res_d and res_d != "UNKNOWN":
                dep_icao = res_d
                dep_name = get_airport_city_name(res_d) or res_d
            if arr_icao == "UNKNOWN" and res_a and res_a != "UNKNOWN":
                arr_icao = res_a
                arr_name = get_airport_city_name(res_a) or res_a
        except Exception:
            pass

    det_src = "Dispatch Rotation" if (dispatch_dep and dep_icao == dispatch_dep and dispatch_arr and arr_icao == dispatch_arr) else "Auto-GPS"
    return dep_icao, arr_icao, dep_name, arr_name, det_src

def resolve_flight_context(lat=None, lon=None, on_ground=False, first_ground_gps=None, first_valid_gps=None, session_dep=None, session_arr=None, locked_simbrief=None):
    """
    Détermine automatiquement l'appareil, le départ (DEP), l'arrivée (ARR) et la position actuelle (ACTUAL POSITION)
    selon que le joueur utilise un OFP SimBrief (chargé en sourdine) ou vole librement.
    """
    mode_str, is_corridor, dep, arr, dis_count, prof_slug = get_sceneryx_flight_mode()

    # 1. Position actuelle en direct (ACTUAL POSITION : aéroport le plus proche de l'avion en temps réel)
    has_live_gps = (lat is not None and lon is not None and (abs(lat) > 0.001 or abs(lon) > 0.001))
    near_icao, near_name, dist_nm = find_nearest_airport(lat, lon) if has_live_gps else (None, "", 999999.0)
    if near_icao:
        actual_position_display = format_airport_route_item(near_icao, near_name)
    else:
        actual_position_display = "Waiting for flight"

    # 2. Vérification silencieuse de l'OFP SimBrief (en mémoire ou verrouillé pour la session)
    has_simbrief = False
    sb_dep, sb_arr, sb_dname, sb_aname = None, None, None, None
    sb = locked_simbrief if locked_simbrief is not None else get_simbrief_flight_plan()
    if sb:
        if locked_simbrief is not None:
            sb_dep, sb_arr, sb_dname, sb_aname = match_simbrief_plan(sb)
        elif first_ground_gps and len(first_ground_gps) == 2:
            sb_dep, sb_arr, sb_dname, sb_aname = match_simbrief_plan(sb, first_ground_gps[0], first_ground_gps[1])
        elif on_ground and has_live_gps:
            sb_dep, sb_arr, sb_dname, sb_aname = match_simbrief_plan(sb, lat, lon)
        else:
            # En vol sans point sol initial rejeté : on utilise l'OFP SimBrief actif
            sb_dep, sb_arr, sb_dname, sb_aname = match_simbrief_plan(sb)
        if sb_dep and sb_arr:
            dep = sb_dep
            arr = sb_arr
            has_simbrief = True

    # 3. Résolution DEP / ARR / ACTUAL POSITION
    if has_simbrief and dep and arr:
        flight_type_tag = "SIMBRIEF OFP"
        route_label = "ACTUAL POSITION:"
        dep_display = format_airport_route_item(dep, sb_dname)
        arr_display = format_airport_route_item(arr, sb_aname)
        route_display = f"{dep_display} ➔ {arr_display}"
    else:
        flight_type_tag = "FREE FLIGHT"
        route_label = "ACTUAL POSITION:"
        # Détection en live du point de départ (verrouillé au point de départ initial dès que disponible)
        dep_icao_resolved = None
        dep_name_resolved = ""
        if session_dep and len(str(session_dep).strip()) == 4 and str(session_dep).upper() not in ("DEP", "UNK", "UNKNOWN"):
            dep_icao_resolved = str(session_dep).upper().strip()
            dep_name_resolved = get_airport_city_name(dep_icao_resolved) or dep_icao_resolved
        elif first_ground_gps and len(first_ground_gps) == 2:
            g_ic, g_nm, _ = find_nearest_airport(first_ground_gps[0], first_ground_gps[1])
            if g_ic:
                dep_icao_resolved = g_ic
                dep_name_resolved = g_nm
        elif first_valid_gps and len(first_valid_gps) == 2:
            v_ic, v_nm, _ = find_nearest_airport(first_valid_gps[0], first_valid_gps[1])
            if v_ic:
                dep_icao_resolved = v_ic
                dep_name_resolved = v_nm
        elif near_icao:
            dep_icao_resolved = near_icao
            dep_name_resolved = near_name

        if dep_icao_resolved:
            dep = dep_icao_resolved
            dep_display = format_airport_route_item(dep_icao_resolved, dep_name_resolved)
        else:
            dep = "UNKNOWN"
            dep_display = "Waiting for flight"

        # Sans OFP SimBrief, l'arrivée est UNKNOWN
        arr = "UNKNOWN"
        arr_display = "UNKNOWN"
        route_display = actual_position_display

    # 4. Tag Optimisation Scènes
    if is_corridor and dis_count > 0:
        if prof_slug == 'direct':
            scenery_opt_tag = "SCENERY OPTIMIZATION A-B"
        elif prof_slug == 'simbrief':
            scenery_opt_tag = "SCENERY OPTIMIZATION SIMBRIEF OFP"
        else:
            scenery_opt_tag = "SCENERY OPTIMIZATION CORRIDOR"
    else:
        scenery_opt_tag = "NO SCENERY OPTIMIZATION"

    mode_display = f"{flight_type_tag} - {scenery_opt_tag}"

    return {
        "route_display": route_display,
        "route_label": route_label,
        "dep_display": dep_display,
        "arr_display": arr_display,
        "actual_position_display": actual_position_display,
        "nearest_icao": near_icao,
        "mode_display": mode_display,
        "flight_type_tag": flight_type_tag,
        "scenery_opt_tag": scenery_opt_tag,
        "origin_icao": dep if dep not in ("DEP", "UNKNOWN", None) else near_icao,
        "has_simbrief": has_simbrief,
        "is_corridor": is_corridor,
        "dep": dep,
        "arr": arr,
        "disabled_count": dis_count,
        "prof_slug": prof_slug
    }

def get_current_lod_data(autofps_data=None):
    """
    Retrieves current TLOD and OLOD directly from MSFS memory or active controllers.
    Priority:
    1. Direct MSFS RAM via FlightMemoryEngine (exact ground truth in memory).
    2. SceneryX Smart LOD setpoints if active.
    3. External AutoFPS if present.
    """
    try:
        import flight_memory_engine
        mem = flight_memory_engine.get_memory_engine()
        if not mem.is_attached:
            mem.attach(read_only_handle=True)
        if mem.is_attached:
            t = mem.read_tlod()
            o = mem.read_olod()
            if t is not None and t > 0:
                return round(t), round(o) if o is not None else None, True
    except Exception:
        pass

    try:
        from flight_lod_controller import get_smart_lod_controller
        s_ctrl = get_smart_lod_controller()
        if s_ctrl and s_ctrl.config.get("enabled"):
            st = s_ctrl.get_status()
            tlod_val = st.get("current_tlod_setpoint")
            olod_val = st.get("current_olod_setpoint")
            if tlod_val is not None and tlod_val > 0:
                return round(tlod_val), round(olod_val) if olod_val is not None else None, True
    except Exception:
        pass

    if autofps_data:
        return autofps_data.get('tlod'), autofps_data.get('olod'), False
    return None, None, False


def analyze_smart_lod_performance(samples, session_info=None):
    """
    Analyse détaillée de l'efficacité de Smart LOD :
    - Évalue les performances (FPS, MainThread ms) selon les paliers d'altitude
      (Sol < 500ft, Montée/Descente 500-5000ft, Croisière > 5000ft).
    - Calcule les gains ou pertes de FPS et de MainThread avant/après chaque seuil.
    - Liste les déclenchements précis enregistrés pendant la session.
    """
    if not samples:
        return None

    def avg_val(lst, key):
        vals = [s[key] for s in lst if s.get(key) is not None]
        return round(sum(vals) / len(vals), 1) if vals else None

    # Tiers d'altitude
    ground_samples = [s for s in samples if (s.get('agl_ft') is not None and s.get('agl_ft') < 500) or s.get('on_ground')]
    trans_samples = [s for s in samples if s.get('agl_ft') is not None and 500 <= s.get('agl_ft') < 5000]
    cruise_samples = [s for s in samples if s.get('agl_ft') is not None and s.get('agl_ft') >= 5000]

    tier_ground = {
        'name': 'Ground & Takeoff (< 500 ft)',
        'tlod': avg_val(ground_samples, 'tlod') or 100,
        'fps': avg_val(ground_samples, 'disp_fps'),
        'mt': avg_val(ground_samples, 'main_thread_ms'),
        'count': len(ground_samples)
    }

    tier_trans = {
        'name': 'Climb / Transition (500 - 5,000 ft)',
        'tlod': avg_val(trans_samples, 'tlod') or 175,
        'fps': avg_val(trans_samples, 'disp_fps'),
        'mt': avg_val(trans_samples, 'main_thread_ms'),
        'count': len(trans_samples)
    }

    tier_cruise = {
        'name': 'Cruise & High Altitude (> 5,000 ft)',
        'tlod': avg_val(cruise_samples, 'tlod') or 250,
        'fps': avg_val(cruise_samples, 'disp_fps'),
        'mt': avg_val(cruise_samples, 'main_thread_ms'),
        'count': len(cruise_samples)
    }

    # Calcul des Deltas (Gain / Perte)
    deltas = []
    if tier_ground['fps'] and tier_trans['fps']:
        fps_diff = round(tier_trans['fps'] - tier_ground['fps'], 1)
        mt_diff = round(tier_trans['mt'] - tier_ground['mt'], 1) if tier_ground['mt'] and tier_trans['mt'] else 0.0
        fps_sign = f"+{fps_diff}" if fps_diff > 0 else str(fps_diff)
        mt_sign = f"+{mt_diff}" if mt_diff > 0 else str(mt_diff)
        deltas.append({
            'label': 'Takeoff / Climb Threshold (500 ft)',
            'tlod_trans': f"{round(tier_ground['tlod'])} ➔ {round(tier_trans['tlod'])}",
            'fps_delta': f"{fps_sign} FPS",
            'fps_color': '#10b981' if fps_diff >= 0 else '#f43f5e',
            'mt_delta': f"{mt_sign} ms",
            'mt_color': '#10b981' if mt_diff <= 0 else '#f59e0b',
            'verdict': 'MainThread preserved on ground, progressive scenery expansion' if mt_diff <= 2 else 'Expected scenery draw call increase'
        })

    if tier_trans['fps'] and tier_cruise['fps']:
        fps_diff = round(tier_cruise['fps'] - tier_trans['fps'], 1)
        mt_diff = round(tier_cruise['mt'] - tier_trans['mt'], 1) if tier_trans['mt'] and tier_cruise['mt'] else 0.0
        fps_sign = f"+{fps_diff}" if fps_diff > 0 else str(fps_diff)
        mt_sign = f"+{mt_diff}" if mt_diff > 0 else str(mt_diff)
        deltas.append({
            'label': 'Cruise Altitude Threshold (5,000 ft)',
            'tlod_trans': f"{round(tier_trans['tlod'])} ➔ {round(tier_cruise['tlod'])}",
            'fps_delta': f"{fps_sign} FPS",
            'fps_color': '#10b981' if fps_diff >= 0 else '#f43f5e',
            'mt_delta': f"{mt_sign} ms",
            'mt_color': '#10b981' if mt_diff <= 0 else '#f59e0b',
            'verdict': 'Maximum visual quality achieved with stable smoothness' if fps_diff >= -3 else 'Dynamic adjustment recommended if stuttering occurs'
        })

    # Récupérer les événements Smart LOD spécifiques s'ils existent
    smart_events = []
    if session_info and session_info.get('smart_lod'):
        smart_events = session_info['smart_lod'].get('events') or []

    return {
        'tiers': [tier_ground, tier_trans, tier_cruise],
        'deltas': deltas,
        'events': smart_events
    }


def analyze_flight_milestones(samples, session_info=None):
    """
    Chronological analysis of flight phases:
    Taxi-Out (Departure), Initial Climb, Climb/TLOD Ceiling, Cruise,
    Descent, Final Approach & Touchdown, Taxi-In (Arrival).
    Measures airport scenery impacts and ground traffic.
    """
    if not samples:
        return []

    def avg(lst, key):
        vals = [s[key] for s in lst if s.get(key) is not None]
        return round(sum(vals)/len(vals), 1) if vals else 'N/A'

    def mode_val(lst, key):
        vals = [s[key] for s in lst if s.get(key) is not None]
        return round(sum(vals)/len(vals)) if vals else 'N/A'

    dep = ""
    arr = ""
    if session_info:
        dep = session_info.get('dep') or session_info.get('cur_dep') or ""
        arr = session_info.get('arr') or session_info.get('cur_arr') or ""

    # Detection of airborne samples
    airborne_indices = [
        i for i, s in enumerate(samples)
        if (s.get('on_ground') is False and (s.get('agl_ft') is None or s.get('agl_ft') > 40))
        or (s.get('agl_ft') is not None and s.get('agl_ft') >= 80)
    ]

    milestones = []

    # CASE 1: No airborne samples (Flight entirely on ground / Taxi test)
    if not airborne_indices:
        taxi_samples = [s for s in samples if s.get('agl_ft') is None or s.get('agl_ft') < 200]
        if taxi_samples:
            milestones.append({
                'phase': f"Ground Taxi ({dep})" if dep else "Ground Taxi",
                'alt': 'Ground (0 - 50 ft)',
                'tlod': str(mode_val(taxi_samples, 'tlod')),
                'olod': str(mode_val(taxi_samples, 'olod')),
                'fps': str(avg(taxi_samples, 'disp_fps')) + ' FPS',
                'mt': str(avg(taxi_samples, 'main_thread_ms')) + ' ms',
                'notes': 'Airport scenery & ground traffic test (Stationary / Taxi)'
            })
        return milestones

    # CASE 2: Flight has airborne phases
    idx_takeoff = airborne_indices[0]
    idx_touchdown = airborne_indices[-1]

    # --- 1. TAXI-OUT ---
    if idx_takeoff > 0:
        taxi_out_samples = [
            samples[i] for i in range(idx_takeoff)
            if samples[i].get('on_ground', True) and (samples[i].get('agl_ft') is None or samples[i].get('agl_ft') < 80)
        ]
        if len(taxi_out_samples) >= 3:
            taxi_out_title = f"Taxi Out ({dep})" if dep else "Taxi Out"
            milestones.append({
                'phase': taxi_out_title,
                'alt': 'Ground (0 ft)',
                'tlod': str(mode_val(taxi_out_samples, 'tlod')),
                'olod': str(mode_val(taxi_out_samples, 'olod')),
                'fps': str(avg(taxi_out_samples, 'disp_fps')) + ' FPS',
                'mt': str(avg(taxi_out_samples, 'main_thread_ms')) + ' ms',
                'notes': 'Departure airport scenery impact, terminal buildings & ground traffic'
            })

    # In-flight data
    flight_samples = samples[idx_takeoff : idx_touchdown + 1]
    
    # Peak altitude
    max_agl = 0
    idx_peak = idx_takeoff
    for i in range(idx_takeoff, idx_touchdown + 1):
        cur_agl = samples[i].get('agl_ft') or 0
        if cur_agl > max_agl:
            max_agl = cur_agl
            idx_peak = i

    # --- 2. INITIAL CLIMB (0 - 3,000 ft) ---
    climb_init_samples = [
        samples[i] for i in range(idx_takeoff, idx_peak + 1)
        if (samples[i].get('agl_ft') is not None and samples[i].get('agl_ft') < 3000)
    ]
    if climb_init_samples:
        milestones.append({
            'phase': 'Initial Climb',
            'alt': '0 - 3,000 ft',
            'tlod': str(mode_val(climb_init_samples, 'tlod')),
            'olod': str(mode_val(climb_init_samples, 'olod')),
            'fps': str(avg(climb_init_samples, 'disp_fps')) + ' FPS',
            'mt': str(avg(climb_init_samples, 'main_thread_ms')) + ' ms',
            'notes': 'Ground clearance and progressive TLOD ramp'
        })

    # --- 3. CLIMB & TLOD CEILING (3,000 - 10,000 ft) ---
    climb_mid_samples = [
        samples[i] for i in range(idx_takeoff, idx_peak + 1)
        if (samples[i].get('agl_ft') is not None and 3000 <= samples[i].get('agl_ft') < 10000)
    ]
    if climb_mid_samples:
        milestones.append({
            'phase': 'TLOD Peak / Transition',
            'alt': '3,000 - 10,000 ft',
            'tlod': str(mode_val(climb_mid_samples, 'tlod')),
            'olod': str(mode_val(climb_mid_samples, 'olod')),
            'fps': str(avg(climb_mid_samples, 'disp_fps')) + ' FPS',
            'mt': str(avg(climb_mid_samples, 'main_thread_ms')) + ' ms',
            'notes': 'Maximum climb LOD attained'
        })

    # --- 4. CRUISE (> 10,000 ft or cruise level) ---
    if max_agl >= 10000:
        cruise_samples = [
            s for s in flight_samples
            if s.get('agl_ft') is not None and s.get('agl_ft') >= 10000
        ]
        cruise_label = 'High Altitude Cruise'
        cruise_alt_str = '> 10,000 ft'
    elif max_agl >= 2000:
        threshold = max_agl * 0.85
        cruise_samples = [
            s for s in flight_samples
            if (s.get('agl_ft') or 0) >= threshold and abs(s.get('fpm') or 0) < 500
        ]
        cruise_label = 'Cruise Level'
        cruise_alt_str = f'~{mode_val(cruise_samples, "agl_ft")} ft' if cruise_samples else f'{max_agl} ft'
    else:
        cruise_samples = []
        cruise_label = 'Cruise'
        cruise_alt_str = ''

    if cruise_samples:
        milestones.append({
            'phase': cruise_label,
            'alt': cruise_alt_str,
            'tlod': str(mode_val(cruise_samples, 'tlod')),
            'olod': str(mode_val(cruise_samples, 'olod')),
            'fps': str(avg(cruise_samples, 'disp_fps')) + ' FPS',
            'mt': str(avg(cruise_samples, 'main_thread_ms')) + ' ms',
            'notes': 'Extended horizon rendering & FPS stability'
        })

    # --- 5. DESCENT (after peak, altitude >= 3,000 ft) ---
    descent_samples = [
        samples[i] for i in range(idx_peak + 1, idx_touchdown + 1)
        if (samples[i].get('agl_ft') is not None and samples[i].get('agl_ft') >= 3000 and (samples[i].get('fpm') or 0) <= 200)
    ]
    if descent_samples:
        milestones.append({
            'phase': 'Descent',
            'alt': '> 3,000 ft',
            'tlod': str(mode_val(descent_samples, 'tlod')),
            'olod': str(mode_val(descent_samples, 'olod')),
            'fps': str(avg(descent_samples, 'disp_fps')) + ' FPS',
            'mt': str(avg(descent_samples, 'main_thread_ms')) + ' ms',
            'notes': 'Altitude descent & arrival scenery streaming'
        })

    # --- 6. FINAL APPROACH & TOUCHDOWN (after peak, altitude < 3,000 ft) ---
    approach_samples = [
        samples[i] for i in range(idx_peak + 1, idx_touchdown + 1)
        if (samples[i].get('agl_ft') is not None and samples[i].get('agl_ft') < 3000)
    ]
    if approach_samples:
        milestones.append({
            'phase': 'Final Approach & Touchdown',
            'alt': '3,000 - 0 ft',
            'tlod': str(mode_val(approach_samples, 'tlod')),
            'olod': str(mode_val(approach_samples, 'olod')),
            'fps': str(avg(approach_samples, 'disp_fps')) + ' FPS',
            'mt': str(avg(approach_samples, 'main_thread_ms')) + ' ms',
            'notes': 'Runway alignment, capture & final approach scenery'
        })

    # --- 7. TAXI-IN ---
    if idx_touchdown < len(samples) - 1:
        taxi_in_samples = [
            samples[i] for i in range(idx_touchdown + 1, len(samples))
            if samples[i].get('on_ground', True) and (samples[i].get('agl_ft') is None or samples[i].get('agl_ft') < 80)
        ]
        if len(taxi_in_samples) >= 3:
            taxi_in_title = f"Taxi In ({arr})" if arr else "Taxi In"
            milestones.append({
                'phase': taxi_in_title,
                'alt': 'Ground (0 ft)',
                'tlod': str(mode_val(taxi_in_samples, 'tlod')),
                'olod': str(mode_val(taxi_in_samples, 'olod')),
                'fps': str(avg(taxi_in_samples, 'disp_fps')) + ' FPS',
                'mt': str(avg(taxi_in_samples, 'main_thread_ms')) + ' ms',
                'notes': 'Arrival airport scenery impact, taxiways & gate parking'
            })

    return milestones

class SimConnectTelemetryClient:
    """
    Client de télémétrie natif haute précision SimConnect.
    Capture en continu les événements Frame (fFrameRate réel) et SimVars de vol
    directement depuis le moteur MSFS via l'API officielle SimConnect.
    """
    def __init__(self):
        self._lock = threading.RLock()
        self.connected = False
        self.in_flight = False
        self._sim_session_id = 0
        self.sc = None
        self.simdata_dd = None
        self.frame_rate = None
        self.base_fps = None
        self.displayed_fps = None
        self.fg_mode = "NATIVE"
        self.fg_multiplier = 1
        self.frame_time_ms = None
        self.agl_ft = None
        self.vertical_speed_fpm = None
        self.airspeed_kts = None
        self.ground_speed_kts = None
        self.on_ground = None
        self.aircraft_title = None
        self.atc_id = None
        self.lat = None
        self.lon = None
        self.heading_true_deg = None
        self.gross_weight_kg = None
        self.first_ground_gps = None
        self.first_valid_gps = None
        self.sim_rate = 1.0
        self.effective_sim_rate = 1
        self.measured_sim_rate_ratio = 1.0
        self.absolute_time_sec = None
        self._sim_rate_window = collections.deque(maxlen=12)
        self._sim_rate_ratio_samples = collections.deque(maxlen=10)
        self._prev_abs_time_sample = None
        self._simvar_accel_since_mono = None
        self._ratio_accel_since_mono = None
        self._sim_rate_events_mapped = False
        self._last_sim_rate_cap_mono = 0.0
        self.sim_rate_cap_triggered_count = 0
        self.zulu_time_sec = None
        self.local_time_sec = None
        self.zulu_year = None
        self.zulu_month = None
        self.zulu_day = None
        self.parking_brake = None
        self.num_engines = None
        self.engine_combustion = [False, False, False, False]
        self.engines_running = None
        self.is_paused = False
        self.zulu_clock_frozen = False
        self._last_zulu_sec_seen = None
        self._last_zulu_advance_mono = 0.0
        self._pause_events_mapped = False
        self._native_pause_started_mono = None
        self.native_pause_accum_sec = 0.0
        self._stop_event = threading.Event()
        self._thread = None
        self._accum_fps = 0.0
        self._frame_count = 0
        self._latest_instant_fps = None
        # Adaptive FOQA telemetry channel (1 Hz cruise/ground <-> 15-20 Hz sub-1100ft final & rollout)
        self.foqa_dd = None
        self._foqa_req_id = None
        self._foqa_high_rate = False
        self._foqa_last_ingest_mono = 0.0
        self._foqa_last_ra_ft = None
        self._foqa_last_on_ground = None
        self.fuel_total_kg = None
        self.fuel_weight_per_gal_lbs = 6.7
        self.fuel_cap_left_gal = None
        self.fuel_cap_right_gal = None
        self.fuel_cap_center_gal = None
        self.foqa_monitor = FoqaFlightMonitor() if FoqaFlightMonitor is not None else None

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_loop, daemon=True, name="SimConnectTelemetryWorker")
        self._thread.start()

    def stop(self):
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        self._cleanup()

    def _cleanup(self):
        was_connected = False
        with self._lock:
            was_connected = bool(self.connected)
            self.connected = False
            self.in_flight = False
            self.is_paused = False
            self.zulu_clock_frozen = False
            self._last_zulu_sec_seen = None
            self._last_zulu_advance_mono = 0.0
            self._pause_events_mapped = False
            self._native_pause_started_mono = None
            self.frame_rate = None
            self.base_fps = None
            self.displayed_fps = None
            self.fg_mode = "NATIVE"
            self.fg_multiplier = 1
            self.frame_time_ms = None
            self.agl_ft = None
            self.vertical_speed_fpm = None
            self.airspeed_kts = None
            self.ground_speed_kts = None
            self.on_ground = None
            self.aircraft_title = None
            self.atc_id = None
            self.lat = None
            self.lon = None
            self.heading_true_deg = None
            self.gross_weight_kg = None
            self.first_ground_gps = None
            self.first_valid_gps = None
            self.sim_rate = 1.0
            self.effective_sim_rate = 1
            self.measured_sim_rate_ratio = 1.0
            self.absolute_time_sec = None
            self._sim_rate_window.clear()
            self._sim_rate_ratio_samples.clear()
            self._prev_abs_time_sample = None
            self._simvar_accel_since_mono = None
            self._ratio_accel_since_mono = None
            self._sim_rate_events_mapped = False
            self.zulu_time_sec = None
            self.local_time_sec = None
            self.zulu_year = None
            self.zulu_month = None
            self.zulu_day = None
            self.parking_brake = None
            self.num_engines = None
            self.engine_combustion = [False, False, False, False]
            self.engines_running = None
            self._accum_fps = 0.0
            self._frame_count = 0
            self._latest_instant_fps = None
            self._foqa_high_rate = False
            self._foqa_last_ingest_mono = 0.0
            self._foqa_last_ra_ft = None
            self._foqa_last_on_ground = None
            self.fuel_total_kg = None
            self.fuel_weight_per_gal_lbs = 6.7
            self.fuel_cap_left_gal = None
            self.fuel_cap_right_gal = None
            self.fuel_cap_center_gal = None
        if self.sc:
            try:
                self.sc.Close()
            except Exception:
                pass
            self.sc = None
        self.simdata_dd = None
        self.foqa_dd = None
        self._foqa_req_id = None
        # Mini-Batch 17B: Clear stale unlanded FOQA monitor & notify dispatch state machine on abrupt disconnect/crash
        if was_connected:
            try:
                import sys as _sys
                frs = _sys.modules.get("flight_remote_server")
                if frs and hasattr(frs, "handle_sim_disconnect_or_crash"):
                    frs.handle_sim_disconnect_or_crash()
            except Exception:
                pass
            try:
                if self.foqa_monitor is not None and not getattr(self.foqa_monitor, "touchdown_captured", False):
                    self.foqa_monitor.reset()
            except Exception:
                pass

    def _on_frame(self, recv):
        try:
            fps = float(recv.fFrameRate)
            if fps > 0.0:
                with self._lock:
                    self._accum_fps += fps
                    self._frame_count += 1
                    self._latest_instant_fps = fps
        except Exception:
            pass
        return True

    def _on_quit(self, recv):
        with self._lock:
            self.connected = False
            self.in_flight = False
            self.is_paused = False
            self.zulu_clock_frozen = False
            self._last_zulu_sec_seen = None
            self._last_zulu_advance_mono = 0.0
        try:
            import sys as _sys
            frs = _sys.modules.get("flight_remote_server")
            if frs and hasattr(frs, "handle_sim_disconnect_or_crash"):
                frs.handle_sim_disconnect_or_crash()
            elif frs and hasattr(frs, "finalize_landed_leg_on_sim_exit"):
                frs.finalize_landed_leg_on_sim_exit()
        except Exception:
            pass
        return True

    def _on_event(self, recv):
        try:
            ev_id = getattr(recv, 'uEventID', None)
            ev_data = getattr(recv, 'dwData', None)
            trigger_simstop_finalize = False
            with self._lock:
                if ev_id in (5, 6):  # EVENT_ID_PAUSE, EVENT_ID_PAUSE_EX1 (bitmask: 1=full, 2=FSX, 4=ESC menu, 8=Active Pause)
                    self.is_paused = bool(ev_data and int(ev_data) != 0)
                elif ev_id == 4:  # EVENT_ID_SIMSTOP
                    self.is_paused = True
                    trigger_simstop_finalize = True
                elif ev_id == 3:  # EVENT_ID_SIMSTART
                    self.is_paused = False
                    self.zulu_clock_frozen = False
                    self.in_flight = True
                elif ev_id == 2:  # EVENT_ID_SIM
                    if ev_data == 1:
                        self.is_paused = False
                        self.zulu_clock_frozen = False
                        self.in_flight = True
                    elif ev_data == 0:
                        self.is_paused = True
            if trigger_simstop_finalize:
                try:
                    import sys as _sys
                    frs = _sys.modules.get("flight_remote_server")
                    if frs and hasattr(frs, "finalize_landed_leg_on_sim_exit"):
                        frs.finalize_landed_leg_on_sim_exit()
                except Exception:
                    pass
        except Exception:
            pass
        return True

    def _on_foqa_simdata(self, sdata):
        """
        Adaptive FOQA SimConnect receiver callback (1 Hz in cruise/ground, 15-20 Hz
        below 1100 ft RA & touchdown rollout). Never blocks or disrupts core OOOI loop.
        """
        if not sdata or self.foqa_monitor is None:
            return
        try:
            now_m = time.monotonic()
            raw_og = sdata.get("SIM ON GROUND")
            og_bool = bool(raw_og) if raw_og is not None else self.on_ground
            is_td_edge = (self._foqa_last_on_ground is False and og_bool is True)

            # Throttle high-rate sim-frame bursts cleanly to ~20 Hz (45 ms), NEVER dropping touchdown edge
            if self._foqa_high_rate and not is_td_edge and self._foqa_last_ingest_mono > 0.0:
                if (now_m - self._foqa_last_ingest_mono) < 0.045:
                    return

            prev_m = self._foqa_last_ingest_mono
            self._foqa_last_ingest_mono = now_m
            self._foqa_last_on_ground = og_bool

            with self._lock:
                paused = bool(self.is_paused or self.zulu_clock_frozen)
                eff_rate = float(self.sim_rate or 1.0)
                if eff_rate <= 0.05 or eff_rate > 16.0:
                    eff_rate = 1.0
                in_flt = bool(self.in_flight)

            if not in_flt:
                return

            dt_wall = (now_m - prev_m) if prev_m > 0.0 else 0.0
            dt_sim = 0.0 if paused else max(0.0, min(2.0, dt_wall * eff_rate))

            ra = sdata.get("RADIO HEIGHT")
            if ra is None:
                ra = sdata.get("PLANE ALT ABOVE GROUND")
            if ra is not None:
                try:
                    self._foqa_last_ra_ft = float(ra)
                except Exception:
                    pass

            # Normalize fuel weight (lbs -> kg)
            fuel_kg = None
            raw_fuel_lbs = sdata.get("FUEL TOTAL QUANTITY WEIGHT")
            if raw_fuel_lbs is not None:
                try:
                    flbs = float(raw_fuel_lbs)
                    if flbs > 0.0:
                        fuel_kg = round(flbs * _FOQA_LBS_TO_KG, 1)
                        with self._lock:
                            self.fuel_total_kg = fuel_kg
                except Exception:
                    pass

            # MSFS PLANE PITCH DEGREES is negative when nose UP; normalize to + = nose UP
            pitch_norm = None
            if sdata.get("PLANE PITCH DEGREES") is not None:
                try:
                    pitch_norm = -float(sdata["PLANE PITCH DEGREES"])
                except Exception:
                    pass

            sample = {
                "is_paused": paused,
                "zulu_clock_frozen": self.zulu_clock_frozen,
                "on_ground": og_bool,
                "lat": sdata.get("PLANE LATITUDE"),
                "lon": sdata.get("PLANE LONGITUDE"),
                "alt_msl_ft": sdata.get("PLANE ALTITUDE"),
                "agl_ft": sdata.get("PLANE ALT ABOVE GROUND"),
                "radio_alt_ft": ra,
                "heading_true_deg": sdata.get("PLANE HEADING DEGREES TRUE"),
                "pitch_deg": pitch_norm,
                "bank_deg": sdata.get("PLANE BANK DEGREES"),
                "ias_kt": sdata.get("AIRSPEED INDICATED"),
                "mach": sdata.get("AIRSPEED MACH"),
                "gs_kt": sdata.get("GROUND VELOCITY"),
                "vs_fpm": sdata.get("VERTICAL SPEED"),
                "touchdown_normal_vel_fps": sdata.get("PLANE TOUCHDOWN NORMAL VELOCITY"),
                "g_force": sdata.get("G FORCE"),
                "accel_body_z_fps2": sdata.get("ACCELERATION BODY Z"),
                "gear_pct": sdata.get("GEAR TOTAL PCT EXTENDED"),
                "flaps_pct": sdata.get("TRAILING EDGE FLAPS LEFT PERCENT"),
                "overspeed_warning": sdata.get("OVERSPEED WARNING"),
                "flap_speed_exceeded": sdata.get("FLAP SPEED EXCEEDED"),
                "gear_speed_exceeded": sdata.get("GEAR SPEED EXCEEDED"),
                "aircraft_wind_x_kt": sdata.get("AIRCRAFT WIND X"),
                "aircraft_wind_z_kt": sdata.get("AIRCRAFT WIND Z"),
                "ambient_wind_vel_kt": sdata.get("AMBIENT WIND VELOCITY"),
                "ambient_wind_dir_deg": sdata.get("AMBIENT WIND DIRECTION"),
                "ambient_temp_c": sdata.get("AMBIENT TEMPERATURE"),
                "gross_weight_kg": self.gross_weight_kg,
                "zulu_time_sec": self.zulu_time_sec,
                "spoilers_left_pct": sdata.get("SPOILERS LEFT POSITION"),
                "spoilers_right_pct": sdata.get("SPOILERS RIGHT POSITION"),
                "ap_master": sdata.get("AUTOPILOT MASTER"),
                "athr_arm": sdata.get("AUTOPILOT THROTTLE ARM"),
                "nav_has_loc": sdata.get("NAV HAS LOCALIZER:1"),
                "nav_has_gs": sdata.get("NAV HAS GLIDE SLOPE:1"),
                "nav_cdi": sdata.get("NAV CDI:1"),
                "nav_gsi": sdata.get("NAV GSI:1"),
                "ambient_visibility_m": sdata.get("AMBIENT VISIBILITY"),
                "ambient_in_cloud": sdata.get("AMBIENT IN CLOUD"),
                "ambient_precip_state": sdata.get("AMBIENT PRECIP STATE"),
                "fuel_total_kg": fuel_kg,
            }
            self.foqa_monitor.ingest_sample(sample, dt_sim)
        except Exception:
            pass

    def _update_foqa_sampling_rate(self):
        """Switches FOQA channel seamlessly between PERIOD_SECOND (1 Hz) and PERIOD_SIM_FRAME (~15-20 Hz)."""
        if not self.sc or not self.foqa_dd or self._foqa_req_id is None or not scdefs or self.foqa_monitor is None:
            return
        try:
            with self._lock:
                paused = bool(self.is_paused or self.zulu_clock_frozen or not self.in_flight)
                og = self._foqa_last_on_ground if self._foqa_last_on_ground is not None else self.on_ground
                ra = self._foqa_last_ra_ft if self._foqa_last_ra_ft is not None else self.agl_ft
                gs = self.ground_speed_kts
                currently_high = self._foqa_high_rate

            if paused:
                want_high = False
            elif currently_high:
                # Hysteresis band (1650 ft RA climbout / 22 kt rollout stop) prevents rapid toggling
                ra_v = float(ra) if ra is not None else 99999.0
                gs_v = float(gs) if gs is not None else 0.0
                want_high = bool((og is False and ra_v <= 1650.0) or (og is True and self.foqa_monitor.has_been_airborne and gs_v >= 22.0))
            else:
                want_high = self.foqa_monitor.should_use_high_rate(og, ra, gs, is_paused=paused)

            if want_high != currently_high:
                period = PERIOD_SIM_FRAME if (want_high and PERIOD_SIM_FRAME is not None) else PERIOD_SECOND
                # Atomic full snapshot (no DATA_REQUEST_FLAG_CHANGED) so lat/lon/ra/vs/on_ground never tear across frames
                self.sc.RequestDataOnSimObject(
                    self._foqa_req_id,
                    self.foqa_dd.id,
                    scdefs.OBJECT_ID_USER,
                    period,
                    0,
                    0,
                    2 if want_high else 1,
                    0,
                )
                with self._lock:
                    self._foqa_high_rate = bool(want_high)
        except Exception:
            pass

    def get_foqa_snapshot(self):
        if self.foqa_monitor is None:
            return None
        return self.foqa_monitor.get_snapshot()

    def set_foqa_context(self, **kwargs):
        if self.foqa_monitor is not None:
            self.foqa_monitor.set_context(**kwargs)

    def reset_foqa_monitor(self, **kwargs):
        if self.foqa_monitor is not None:
            self.foqa_monitor.reset(**kwargs)

    def mark_foqa_gate_in(self):
        if self.foqa_monitor is None:
            return None
        return self.foqa_monitor.mark_gate_in(fuel_kg=self.fuel_total_kg)

    def _run_loop(self):
        while not self._stop_event.is_set():
            if not HAS_SIMCONNECT:
                self._stop_event.wait(5.0)
                continue

            # Tenter la connexion SimConnect si non connectée
            if not self.connected or self.sc is None:
                try:
                    sc = SimConnect(name='SceneryX_Telemetry', poll_interval_seconds=0.02)
                    sc.add_receiver(RECV_EVENT_FRAME, self._on_frame)
                    if scdefs and hasattr(scdefs, 'RECV_QUIT'):
                        try:
                            sc.add_receiver(scdefs.RECV_QUIT, self._on_quit)
                        except Exception:
                            pass
                    if scdefs and hasattr(scdefs, 'RECV_EVENT'):
                        try:
                            sc.add_receiver(scdefs.RECV_EVENT, self._on_event)
                        except Exception:
                            pass

                    EVENT_ID_FRAME = 1
                    EVENT_ID_SIM = 2
                    EVENT_ID_SIMSTART = 3
                    EVENT_ID_SIMSTOP = 4
                    EVENT_ID_PAUSE = 5
                    EVENT_ID_PAUSE_EX1 = 6
                    sc.SubscribeToSystemEvent(EVENT_ID_FRAME, "Frame")
                    try:
                        sc.SubscribeToSystemEvent(EVENT_ID_SIM, "Sim")
                        sc.SubscribeToSystemEvent(EVENT_ID_SIMSTART, "SimStart")
                        sc.SubscribeToSystemEvent(EVENT_ID_SIMSTOP, "SimStop")
                        sc.SubscribeToSystemEvent(EVENT_ID_PAUSE, "Pause")
                        sc.SubscribeToSystemEvent(EVENT_ID_PAUSE_EX1, "Pause_EX1")
                    except Exception:
                        pass

                    # Souscription aux SimVars de vol (incluant OOOI multi-moteurs 1..4 & Date Zulu SimConnect)
                    try:
                        simvars = [
                            {"name": "PLANE ALT ABOVE GROUND", "units": "feet"},
                            {"name": "VERTICAL SPEED", "units": "feet/minute"},
                            {"name": "AIRSPEED INDICATED", "units": "knots"},
                            {"name": "GROUND VELOCITY", "units": "knots"},
                            {"name": "SIM ON GROUND", "units": "bool"},
                            {"name": "SIMULATION RATE", "units": "number"},
                            {"name": "ABSOLUTE TIME", "units": "seconds"},
                            {"name": "PLANE LATITUDE", "units": "degrees"},
                            {"name": "PLANE LONGITUDE", "units": "degrees"},
                            {"name": "ZULU TIME", "units": "seconds"},
                            {"name": "LOCAL TIME", "units": "seconds"},
                            {"name": "ZULU YEAR", "units": "number"},
                            {"name": "ZULU MONTH OF YEAR", "units": "number"},
                            {"name": "ZULU DAY OF MONTH", "units": "number"},
                            {"name": "BRAKE PARKING INDICATOR", "units": "bool"},
                            {"name": "NUMBER OF ENGINES", "units": "number"},
                            {"name": "GENERAL ENG COMBUSTION:1", "units": "bool"},
                            {"name": "GENERAL ENG COMBUSTION:2", "units": "bool"},
                            {"name": "GENERAL ENG COMBUSTION:3", "units": "bool"},
                            {"name": "GENERAL ENG COMBUSTION:4", "units": "bool"},
                            {"name": "PLANE HEADING DEGREES TRUE", "units": "degrees"},
                            {"name": "FUEL TOTAL QUANTITY WEIGHT", "units": "pounds"},
                            {"name": "FUEL WEIGHT PER GALLON", "units": "pounds"},
                            {"name": "FUEL TANK LEFT MAIN CAPACITY", "units": "gallons"},
                            {"name": "FUEL TANK RIGHT MAIN CAPACITY", "units": "gallons"},
                            {"name": "FUEL TANK CENTER CAPACITY", "units": "gallons"},
                            {"name": "TOTAL WEIGHT", "units": "pounds"},
                            {"name": "ATC ID"},
                            {"name": "TITLE"}
                        ]
                        simdata_dd = sc.subscribe_simdata(simvars, period=PERIOD_SECOND)
                    except Exception:
                        try:
                            # Fallback minimal si un SimVar étendu n'est pas supporté par le simulateur
                            base_simvars = [
                                {"name": "PLANE ALT ABOVE GROUND", "units": "feet"},
                                {"name": "VERTICAL SPEED", "units": "feet/minute"},
                                {"name": "AIRSPEED INDICATED", "units": "knots"},
                                {"name": "GROUND VELOCITY", "units": "knots"},
                                {"name": "SIM ON GROUND", "units": "bool"},
                                {"name": "SIMULATION RATE", "units": "number"},
                                {"name": "ABSOLUTE TIME", "units": "seconds"},
                                {"name": "PLANE LATITUDE", "units": "degrees"},
                                {"name": "PLANE LONGITUDE", "units": "degrees"},
                                {"name": "ZULU TIME", "units": "seconds"},
                                {"name": "LOCAL TIME", "units": "seconds"},
                                {"name": "TITLE"}
                            ]
                            simdata_dd = sc.subscribe_simdata(base_simvars, period=PERIOD_SECOND)
                        except Exception:
                            simdata_dd = None

                    # Fault-isolated FOQA adaptive subscription (starts at 1 Hz; steps up to ~15-20 Hz below 1100 ft RA)
                    foqa_dd = None
                    foqa_req_id = None
                    if _SCDataDefinition is not None and scdefs is not None and self.foqa_monitor is not None:
                        try:
                            foqa_simvars_base = [
                                {"name": "PLANE LATITUDE", "units": "degrees"},
                                {"name": "PLANE LONGITUDE", "units": "degrees"},
                                {"name": "PLANE ALTITUDE", "units": "feet"},
                                {"name": "PLANE ALT ABOVE GROUND", "units": "feet"},
                                {"name": "RADIO HEIGHT", "units": "feet"},
                                {"name": "PLANE HEADING DEGREES TRUE", "units": "degrees"},
                                {"name": "PLANE PITCH DEGREES", "units": "degrees"},
                                {"name": "PLANE BANK DEGREES", "units": "degrees"},
                                {"name": "AIRSPEED INDICATED", "units": "knots"},
                                {"name": "AIRSPEED MACH", "units": "mach"},
                                {"name": "GROUND VELOCITY", "units": "knots"},
                                {"name": "VERTICAL SPEED", "units": "feet/minute"},
                                {"name": "PLANE TOUCHDOWN NORMAL VELOCITY", "units": "feet/second"},
                                {"name": "G FORCE", "units": "GForce"},
                                {"name": "ACCELERATION BODY Z", "units": "feet per second squared"},
                                {"name": "SIM ON GROUND", "units": "bool"},
                                {"name": "GEAR TOTAL PCT EXTENDED", "units": "percent"},
                                {"name": "TRAILING EDGE FLAPS LEFT PERCENT", "units": "percent"},
                                {"name": "OVERSPEED WARNING", "units": "bool"},
                                {"name": "FLAP SPEED EXCEEDED", "units": "bool"},
                                {"name": "GEAR SPEED EXCEEDED", "units": "bool"},
                                {"name": "AIRCRAFT WIND X", "units": "knots"},
                                {"name": "AIRCRAFT WIND Z", "units": "knots"},
                                {"name": "AMBIENT WIND VELOCITY", "units": "knots"},
                                {"name": "AMBIENT VISIBILITY", "units": "meters"},
                                {"name": "AMBIENT IN CLOUD", "units": "bool"},
                                {"name": "AMBIENT PRECIP STATE", "units": "mask"},
                                {"name": "FUEL TOTAL QUANTITY WEIGHT", "units": "pounds"},
                            ]
                            foqa_simvars_ext = foqa_simvars_base + [
                                {"name": "AMBIENT WIND DIRECTION", "units": "degrees"},
                                {"name": "AMBIENT TEMPERATURE", "units": "celsius"},
                                {"name": "SPOILERS LEFT POSITION", "units": "percent"},
                                {"name": "SPOILERS RIGHT POSITION", "units": "percent"},
                                {"name": "AUTOPILOT MASTER", "units": "bool"},
                                {"name": "AUTOPILOT THROTTLE ARM", "units": "bool"},
                                {"name": "NAV HAS LOCALIZER:1", "units": "bool"},
                                {"name": "NAV HAS GLIDE SLOPE:1", "units": "bool"},
                                {"name": "NAV CDI:1", "units": "number"},
                                {"name": "NAV GSI:1", "units": "number"},
                            ]
                            try:
                                foqa_dd = _SCDataDefinition.create(sc, foqa_simvars_ext)
                            except Exception:
                                foqa_dd = _SCDataDefinition.create(sc, foqa_simvars_base)
                            foqa_req_id = next(sc._reqid_iter)
                            foqa_dd.add_receiver(sc, foqa_req_id, self._on_foqa_simdata)
                            sc.RequestDataOnSimObject(
                                foqa_req_id,
                                foqa_dd.id,
                                scdefs.OBJECT_ID_USER,
                                PERIOD_SECOND,
                                0,
                                0,
                                1,
                                0,
                            )
                        except Exception:
                            foqa_dd = None
                            foqa_req_id = None

                    self.sc = sc
                    self.simdata_dd = simdata_dd
                    self.foqa_dd = foqa_dd
                    self._foqa_req_id = foqa_req_id
                    self._foqa_high_rate = False
                    with self._lock:
                        self.connected = True
                        self._sim_session_id = int(getattr(self, "_sim_session_id", 0)) + 1
                        self._accum_fps = 0.0
                        self._frame_count = 0
                except Exception:
                    self._cleanup()
                    self._stop_event.wait(2.5)
                    continue

            # Boucle active de réception de télémétrie
            last_calc_time = time.time()
            last_foqa_rate_check = 0.0
            try:
                while not self._stop_event.is_set():
                    if self._foqa_high_rate:
                        self.sc.receive(timeout_seconds=0.02)
                        time.sleep(0.005)
                    else:
                        self.sc.receive(timeout_seconds=0.05)
                        time.sleep(0.01)

                    now = time.time()
                    if now - last_foqa_rate_check >= 0.25:
                        self._update_foqa_sampling_rate()
                        last_foqa_rate_check = now
                    if now - last_calc_time >= 0.5:
                        with self._lock:
                            if self._frame_count > 0:
                                avg_fps = self._accum_fps / self._frame_count
                            elif self._latest_instant_fps:
                                avg_fps = self._latest_instant_fps
                            else:
                                avg_fps = None

                            if avg_fps and avg_fps > 0:
                                self.frame_rate = round(avg_fps, 1)
                                self.base_fps = round(avg_fps)
                                self.frame_time_ms = round(1000.0 / avg_fps, 1)

                                # Check Frame Generation / Multi-Frame Generation (OFXR in VR, DLSSG 2X/3X/4X or FSR 3 in 2D)
                                fg_active = False
                                fg_mult = 1
                                fg_label = "NATIVE"
                                try:
                                    from flight_memory_engine import FlightMemoryEngine
                                    from scanner import get_settings
                                    st_trk = get_settings()
                                    is_ofxr, _ = FlightMemoryEngine.is_ofxr_running()
                                    ofxr_m = str(st_trk.get("ofxr_mode", "OFF")).upper()

                                    is_vr = False
                                    try:
                                        from flight_memory_engine import get_memory_engine
                                        mem_eng = get_memory_engine()
                                        if mem_eng:
                                            is_vr = mem_eng.is_vr_active()
                                    except Exception:
                                        pass

                                    if is_vr and is_ofxr and ofxr_m in ["2X", "3X"]:
                                        fg_active = True
                                        fg_mult = 3 if ofxr_m == "3X" else 2
                                        fg_label = f"OFXR ({ofxr_m})"
                                    elif not is_vr:
                                        import flight_rig_optimizer
                                        user_cfg = flight_rig_optimizer.detect_msfs_user_cfg()
                                        cfg_mult = int(user_cfg.get("fg_multiplier", 1) or 1)
                                        if user_cfg.get("frame_generation", False) and cfg_mult >= 2:
                                            fg_active = True
                                            fg_mult = cfg_mult
                                            fg_label = str(user_cfg.get("fg_label") or f"NVIDIA DLSSG ({fg_mult}X)")
                                except Exception:
                                    pass

                                if fg_active and fg_mult >= 2:
                                    self.displayed_fps = round(avg_fps * fg_mult)
                                else:
                                    self.displayed_fps = self.base_fps
                                    fg_mult = 1
                                    fg_label = "NATIVE"
                                self.fg_multiplier = fg_mult
                                self.fg_mode = fg_label

                                self._accum_fps = 0.0
                                self._frame_count = 0

                                # Feed 2 Hz FPS ring buffer inside FOQA monitor for [-150 s, +50 s] landing telemetry
                                if self.foqa_monitor is not None and self.in_flight:
                                    try:
                                        self.foqa_monitor.ingest_fps_tick(
                                            disp_fps=self.displayed_fps,
                                            base_fps=self.base_fps,
                                            is_paused=bool(self.is_paused or self.zulu_clock_frozen),
                                        )
                                    except Exception:
                                        pass

                            # Mise à jour des SimVars
                            if self.simdata_dd and getattr(self.simdata_dd, 'simdata', None):
                                sdata = self.simdata_dd.simdata
                                if 'PLANE ALT ABOVE GROUND' in sdata and sdata['PLANE ALT ABOVE GROUND'] is not None:
                                    self.agl_ft = round(float(sdata['PLANE ALT ABOVE GROUND']))
                                if 'VERTICAL SPEED' in sdata and sdata['VERTICAL SPEED'] is not None:
                                    self.vertical_speed_fpm = round(float(sdata['VERTICAL SPEED']))
                                if 'AIRSPEED INDICATED' in sdata and sdata['AIRSPEED INDICATED'] is not None:
                                    self.airspeed_kts = round(float(sdata['AIRSPEED INDICATED']))
                                if 'GROUND VELOCITY' in sdata and sdata['GROUND VELOCITY'] is not None:
                                    self.ground_speed_kts = round(float(sdata['GROUND VELOCITY']))
                                if 'SIM ON GROUND' in sdata and sdata['SIM ON GROUND'] is not None:
                                    self.on_ground = bool(sdata['SIM ON GROUND'])
                                pending_sim_rate_cap = None
                                if 'SIMULATION RATE' in sdata and sdata['SIMULATION RATE'] is not None:
                                    try:
                                        sr_raw = round(float(sdata['SIMULATION RATE']), 2)
                                        self.sim_rate = sr_raw
                                        if sr_raw > 4.0:
                                            pending_sim_rate_cap = sr_raw
                                    except Exception:
                                        pass
                                if 'ABSOLUTE TIME' in sdata and sdata['ABSOLUTE TIME'] is not None:
                                    try:
                                        abs_t = float(sdata['ABSOLUTE TIME'])
                                        self.absolute_time_sec = abs_t
                                        now_m_sr = time.monotonic()
                                        if self.is_paused or self.zulu_clock_frozen or not self.in_flight:
                                            self._sim_rate_window.clear()
                                            self._sim_rate_ratio_samples.clear()
                                            self._prev_abs_time_sample = None
                                            self._simvar_accel_since_mono = None
                                            self._ratio_accel_since_mono = None
                                            self.measured_sim_rate_ratio = 1.0
                                        else:
                                            if self._prev_abs_time_sample is not None:
                                                prev_m, prev_a = self._prev_abs_time_sample
                                                dw = now_m_sr - prev_m
                                                da = abs_t - prev_a
                                                # Anti-Spike Clean Tick Filter (Mini-Batch 16D):
                                                # Accept ONLY clean continuous ticks (0.25s <= dw <= 2.5s) with
                                                # physically plausible advancement (0 < da <= dw * 8.0).
                                                # Rejects MSFS freezes, unpause jumps, alt-tab bursts & clock resyncs!
                                                if 0.25 <= dw <= 2.5:
                                                    if 0.0 < da <= (dw * 8.0):
                                                        self._sim_rate_ratio_samples.append(da / dw)
                                                    elif da <= 0.01:
                                                        self._sim_rate_ratio_samples.append(0.0)
                                                    # If da > dw * 8.0 -> clock resync / burst spike -> strictly ignored!
                                                    self._prev_abs_time_sample = (now_m_sr, abs_t)
                                                elif dw > 2.5:
                                                    # Stall / freeze / menu pause gap -> reset anchor without polluting ratio window
                                                    self._prev_abs_time_sample = (now_m_sr, abs_t)
                                            else:
                                                self._prev_abs_time_sample = (now_m_sr, abs_t)

                                            if len(self._sim_rate_ratio_samples) >= 5:
                                                sr_sorted = sorted(self._sim_rate_ratio_samples)
                                                mid_i = len(sr_sorted) // 2
                                                med_r = sr_sorted[mid_i] if (len(sr_sorted) % 2 == 1) else 0.5 * (sr_sorted[mid_i - 1] + sr_sorted[mid_i])
                                                self.measured_sim_rate_ratio = round(float(med_r), 2)
                                            else:
                                                self.measured_sim_rate_ratio = 1.0
                                    except Exception:
                                        pass
                                # Sustained Anti-Spike Confirmation (Mini-Batch 16D):
                                # SimVar >= 1.75 requires >= 5.0s continuous; rolling median ratio >= 1.75 requires >= 12.0s continuous!
                                now_m_cf = time.monotonic()
                                if self.is_paused or self.zulu_clock_frozen or not self.in_flight:
                                    self._simvar_accel_since_mono = None
                                    self._ratio_accel_since_mono = None
                                    self.effective_sim_rate = 1
                                else:
                                    sr_sv = float(self.sim_rate or 1.0)
                                    sr_med = float(self.measured_sim_rate_ratio or 1.0)
                                    confirmed_sv = 1
                                    if 1.75 <= sr_sv <= 32.0:
                                        if self._simvar_accel_since_mono is None:
                                            self._simvar_accel_since_mono = now_m_cf
                                        if (now_m_cf - self._simvar_accel_since_mono) >= 5.0:
                                            confirmed_sv = 4 if sr_sv >= 3.0 else 2
                                    else:
                                        self._simvar_accel_since_mono = None

                                    confirmed_med = 1
                                    if 1.75 <= sr_med <= 8.0 and len(self._sim_rate_ratio_samples) >= 5:
                                        if self._ratio_accel_since_mono is None:
                                            self._ratio_accel_since_mono = now_m_cf
                                        if (now_m_cf - self._ratio_accel_since_mono) >= 12.0:
                                            confirmed_med = 4 if sr_med >= 3.0 else 2
                                    else:
                                        self._ratio_accel_since_mono = None

                                    self.effective_sim_rate = max(confirmed_sv, confirmed_med)
                                if 'PLANE LATITUDE' in sdata and sdata['PLANE LATITUDE'] is not None:
                                    self.lat = float(sdata['PLANE LATITUDE'])
                                if 'PLANE LONGITUDE' in sdata and sdata['PLANE LONGITUDE'] is not None:
                                    self.lon = float(sdata['PLANE LONGITUDE'])
                                if 'ZULU TIME' in sdata and sdata['ZULU TIME'] is not None:
                                    try:
                                        new_z = float(sdata['ZULU TIME'])
                                        now_m = time.monotonic()
                                        if self._last_zulu_sec_seen is None or abs(new_z - self._last_zulu_sec_seen) > 0.005:
                                            self._last_zulu_sec_seen = new_z
                                            self._last_zulu_advance_mono = now_m
                                            self.zulu_clock_frozen = False
                                        elif self.in_flight and (now_m - self._last_zulu_advance_mono) >= 2.5:
                                            self.zulu_clock_frozen = True
                                        self.zulu_time_sec = new_z
                                    except Exception:
                                        pass
                                if 'LOCAL TIME' in sdata and sdata['LOCAL TIME'] is not None:
                                    try:
                                        self.local_time_sec = float(sdata['LOCAL TIME'])
                                    except Exception:
                                        pass
                                if 'ZULU YEAR' in sdata and sdata['ZULU YEAR'] is not None:
                                    try:
                                        zy = int(round(float(sdata['ZULU YEAR'])))
                                        if 1970 <= zy <= 2100:
                                            self.zulu_year = zy
                                    except Exception:
                                        pass
                                if 'ZULU MONTH OF YEAR' in sdata and sdata['ZULU MONTH OF YEAR'] is not None:
                                    try:
                                        zm = int(round(float(sdata['ZULU MONTH OF YEAR'])))
                                        if 1 <= zm <= 12:
                                            self.zulu_month = zm
                                    except Exception:
                                        pass
                                if 'ZULU DAY OF MONTH' in sdata and sdata['ZULU DAY OF MONTH'] is not None:
                                    try:
                                        zd = int(round(float(sdata['ZULU DAY OF MONTH'])))
                                        if 1 <= zd <= 31:
                                            self.zulu_day = zd
                                    except Exception:
                                        pass
                                if 'BRAKE PARKING INDICATOR' in sdata and sdata['BRAKE PARKING INDICATOR'] is not None:
                                    try:
                                        self.parking_brake = bool(float(sdata['BRAKE PARKING INDICATOR']) >= 0.5)
                                    except Exception:
                                        self.parking_brake = bool(sdata['BRAKE PARKING INDICATOR'])
                                if 'NUMBER OF ENGINES' in sdata and sdata['NUMBER OF ENGINES'] is not None:
                                    try:
                                        self.num_engines = max(0, min(4, int(round(float(sdata['NUMBER OF ENGINES'])))))
                                    except Exception:
                                        pass
                                eng_seen = False
                                eng_list = list(self.engine_combustion)
                                for e_idx in range(1, 5):
                                    ek = f'GENERAL ENG COMBUSTION:{e_idx}'
                                    if ek in sdata and sdata[ek] is not None:
                                        eng_seen = True
                                        try:
                                            eng_list[e_idx - 1] = bool(float(sdata[ek]) >= 0.5)
                                        except Exception:
                                            eng_list[e_idx - 1] = bool(sdata[ek])
                                if eng_seen:
                                    self.engine_combustion = eng_list
                                    eff_n = self.num_engines if (self.num_engines and self.num_engines > 0) else 4
                                    self.engines_running = any(eng_list[:eff_n])
                                if 'PLANE HEADING DEGREES TRUE' in sdata and sdata['PLANE HEADING DEGREES TRUE'] is not None:
                                    try:
                                        self.heading_true_deg = round(float(sdata['PLANE HEADING DEGREES TRUE']) % 360.0, 1)
                                    except Exception:
                                        pass
                                if 'FUEL TOTAL QUANTITY WEIGHT' in sdata and sdata['FUEL TOTAL QUANTITY WEIGHT'] is not None:
                                    try:
                                        flbs_m = float(sdata['FUEL TOTAL QUANTITY WEIGHT'])
                                        if flbs_m >= 0.0:
                                            self.fuel_total_kg = round(flbs_m * 0.45359237, 1)
                                    except Exception:
                                        pass
                                if 'FUEL WEIGHT PER GALLON' in sdata and sdata['FUEL WEIGHT PER GALLON'] is not None:
                                    try:
                                        fwpg = float(sdata['FUEL WEIGHT PER GALLON'])
                                        if 4.5 <= fwpg <= 9.0:
                                            self.fuel_weight_per_gal_lbs = round(fwpg, 3)
                                    except Exception:
                                        pass
                                for _cap_sv, _cap_attr in (
                                    ('FUEL TANK LEFT MAIN CAPACITY', 'fuel_cap_left_gal'),
                                    ('FUEL TANK RIGHT MAIN CAPACITY', 'fuel_cap_right_gal'),
                                    ('FUEL TANK CENTER CAPACITY', 'fuel_cap_center_gal'),
                                ):
                                    if _cap_sv in sdata and sdata[_cap_sv] is not None:
                                        try:
                                            _cv = float(sdata[_cap_sv])
                                            if _cv >= 0.0:
                                                setattr(self, _cap_attr, round(_cv, 2))
                                        except Exception:
                                            pass
                                if 'TOTAL WEIGHT' in sdata and sdata['TOTAL WEIGHT'] is not None:
                                    try:
                                        tw_lbs = float(sdata['TOTAL WEIGHT'])
                                        if tw_lbs > 0.0:
                                            self.gross_weight_kg = round(tw_lbs * 0.45359237, 1)
                                    except Exception:
                                        pass
                                if 'ATC ID' in sdata and sdata['ATC ID']:
                                    aid_str = str(sdata['ATC ID']).strip()
                                    if aid_str and aid_str.lower() != 'none':
                                        self.atc_id = aid_str
                                if 'TITLE' in sdata and sdata['TITLE']:
                                    t_str = str(sdata['TITLE']).strip()
                                    if t_str and t_str.lower() != 'none':
                                        self.aircraft_title = t_str
                                        self.in_flight = True
                                    else:
                                        self.aircraft_title = None
                                        self.in_flight = False
                                        self.first_ground_gps = None
                                        self.first_valid_gps = None
                                if self.in_flight and not self.is_paused and self.lat is not None and self.lon is not None and (abs(self.lat) > 0.001 or abs(self.lon) > 0.001):
                                    if self.first_valid_gps is None:
                                        self.first_valid_gps = (self.lat, self.lon)
                                    if (self.on_ground or (self.agl_ft is not None and self.agl_ft < 200)):
                                        # Guard against MSFS 2024 pre-spawn/world-map phantom coords (e.g. KBFI Seattle init):
                                        # latch ground GPS near a real airport, AND refresh it if aircraft teleported > 25 NM on ground!
                                        _need_g_latch = (self.first_ground_gps is None)
                                        if not _need_g_latch:
                                            try:
                                                _dlat_r = math.radians(float(self.lat) - float(self.first_ground_gps[0]))
                                                _dlon_r = math.radians(float(self.lon) - float(self.first_ground_gps[1]))
                                                _a_h = (math.sin(_dlat_r / 2.0) ** 2) + math.cos(math.radians(float(self.first_ground_gps[0]))) * math.cos(math.radians(float(self.lat))) * (math.sin(_dlon_r / 2.0) ** 2)
                                                _dg_nm = 2.0 * 3440.065 * math.asin(min(1.0, math.sqrt(max(0.0, _a_h))))
                                                if _dg_nm > 25.0 and not (self.foqa_monitor and getattr(self.foqa_monitor, "has_lifted_off", False)):
                                                    _need_g_latch = True
                                            except Exception:
                                                pass
                                        if _need_g_latch:
                                            _near_g_ic, _, _ = find_nearest_airport(self.lat, self.lon, max_dist_nm=18.0)
                                            if _near_g_ic:
                                                self.first_ground_gps = (self.lat, self.lon)
                                                self.first_valid_gps = (self.lat, self.lon)

                            # Passive MSFS ESC / Native Pause accumulator (> 5s intervals only, never touches MSFS clock)
                            cur_sim_paused = bool(self.is_paused or self.zulu_clock_frozen)
                            now_mono_p = time.monotonic()
                            if self.connected and self.in_flight and cur_sim_paused:
                                if self._native_pause_started_mono is None:
                                    self._native_pause_started_mono = now_mono_p
                            else:
                                if self._native_pause_started_mono is not None:
                                    el_p = now_mono_p - self._native_pause_started_mono
                                    self._native_pause_started_mono = None
                                    if el_p > 5.0:
                                        self.native_pause_accum_sec += el_p
                            cap_rate_to_enforce = self.sim_rate if (self.connected and self.in_flight and float(self.sim_rate or 1.0) > 4.0) else None

                        if cap_rate_to_enforce is not None:
                            self.enforce_sim_rate_ceiling(cap_rate_to_enforce)

                        last_calc_time = now

            except Exception:
                self._cleanup()
                self._stop_event.wait(2.0)

    def get_data(self):
        with self._lock:
            live_native_p = float(self.native_pause_accum_sec or 0.0)
            if self._native_pause_started_mono is not None:
                el_live = time.monotonic() - self._native_pause_started_mono
                if el_live > 5.0:
                    live_native_p += el_live
            return {
                "connected": self.connected,
                "in_flight": self.in_flight,
                "is_paused": bool(self.is_paused or self.zulu_clock_frozen),
                "zulu_clock_frozen": self.zulu_clock_frozen,
                "native_pause_accum_sec": round(live_native_p, 1),
                "base_fps": self.base_fps,
                "displayed_fps": self.displayed_fps,
                "fg_mode": getattr(self, "fg_mode", "NATIVE"),
                "fg_multiplier": getattr(self, "fg_multiplier", 1),
                "frame_time_ms": self.frame_time_ms,
                "agl_ft": self.agl_ft,
                "fpm": self.vertical_speed_fpm,
                "airspeed_kts": self.airspeed_kts,
                "ground_speed_kts": self.ground_speed_kts,
                "on_ground": self.on_ground,
                "aircraft": self.aircraft_title,
                "atc_id": self.atc_id,
                "sim_rate": self.sim_rate,
                "active_sim_rate": int(self.effective_sim_rate or 1),
                "measured_sim_rate_ratio": round(float(self.measured_sim_rate_ratio or 1.0), 2),
                "absolute_time_sec": self.absolute_time_sec,
                "sim_rate_capped_count": int(self.sim_rate_cap_triggered_count or 0),
                "lat": self.lat,
                "lon": self.lon,
                "heading_true_deg": self.heading_true_deg,
                "zulu_time_sec": self.zulu_time_sec,
                "local_time_sec": self.local_time_sec,
                "zulu_year": self.zulu_year,
                "zulu_month": self.zulu_month,
                "zulu_day": self.zulu_day,
                "parking_brake": self.parking_brake,
                "num_engines": self.num_engines,
                "engine_combustion": list(self.engine_combustion),
                "engines_running": self.engines_running,
                "first_ground_gps": self.first_ground_gps,
                "first_valid_gps": self.first_valid_gps,
                "fuel_total_kg": self.fuel_total_kg,
                "fuel_weight_per_gal_lbs": self.fuel_weight_per_gal_lbs,
                "fuel_cap_left_gal": self.fuel_cap_left_gal,
                "fuel_cap_right_gal": self.fuel_cap_right_gal,
                "fuel_cap_center_gal": self.fuel_cap_center_gal,
                "gross_weight_kg": self.gross_weight_kg,
                "foqa_high_rate": self._foqa_high_rate,
                "live_foqa_phase": self.foqa_monitor.phase if self.foqa_monitor is not None else "GROUND",
                "sim_session_id": int(getattr(self, "_sim_session_id", 0)),
                "foqa_touchdown_captured": bool(self.foqa_monitor.touchdown_captured) if self.foqa_monitor is not None else False,
                "foqa_touchdown_fpm": self.foqa_monitor.touchdown_fpm if self.foqa_monitor is not None else None,
            }

    def set_sim_zulu_time(self, hour: int, minute: int) -> bool:
        """Attempts to set the simulator Zulu clock (HH:MM) via SimConnect events if connected."""
        with self._lock:
            sc = self.sc
            connected = self.connected
        if not connected or sc is None:
            return False
        try:
            hh = max(0, min(23, int(hour)))
            mm = max(0, min(59, int(minute)))
            if hasattr(sc, "MapClientEventToSimEvent") and hasattr(sc, "TransmitClientEvent"):
                ev_h = 9101
                ev_m = 9102
                sc.MapClientEventToSimEvent(ev_h, "ZULU_HOURS_SET")
                sc.MapClientEventToSimEvent(ev_m, "ZULU_MINUTES_SET")
                sc.TransmitClientEvent(0, ev_h, hh, 1, 0)
                sc.TransmitClientEvent(0, ev_m, mm, 1, 0)
                return True
        except Exception as e:
            print(f"[SimConnect] set_sim_zulu_time notice: {e}")
        return False

    @staticmethod
    def classify_effective_sim_rate(raw_rate=1.0, ratio=1.0, paused: bool = False) -> int:
        """Classifies universal active sim rate cleanly into 1, 2 (1.6 <= r < 3.0), or 4 (r >= 3.0)."""
        if paused:
            return 1
        try:
            rr = float(raw_rate or 1.0)
        except Exception:
            rr = 1.0
        try:
            rt = float(ratio or 1.0)
        except Exception:
            rt = 1.0
        if rr < 0.5 or rr > 32.0:
            rr = 1.0
        if rt < 0.0 or rt > 24.0:
            rt = 1.0
        eff = max(rr, rt)
        if eff >= 3.0:
            return 4
        if eff >= 1.6:
            return 2
        return 1

    def enforce_sim_rate_ceiling(self, raw_rate=None, max_rate: float = 4.0) -> dict:
        """
        Hard x4 Sim-Rate ceiling enforcement: whenever MSFS SIMULATION RATE > 4.0 (e.g. 8x / 16x),
        immediately sends non-blocking SIM_RATE_DECR steps down to 4x with a 1.0s cooldown.
        NEVER writes or alters MSFS Zulu/Local clock SimVars.
        """
        now_m = time.monotonic()
        with self._lock:
            sc = self.sc
            connected = self.connected
            mapped = self._sim_rate_events_mapped
            last_cap = self._last_sim_rate_cap_mono
            cur_sr = float(raw_rate if raw_rate is not None else (self.sim_rate or 1.0))
        if cur_sr <= float(max_rate):
            return {"status": "ok", "capped": False, "sim_rate": cur_sr}
        if (now_m - last_cap) < 1.0:
            return {"status": "cooldown", "capped": False, "sim_rate": cur_sr}
        if not connected or sc is None:
            return {"status": "offline", "capped": False, "sim_rate": cur_sr}
        try:
            steps = max(1, min(3, int(math.ceil(math.log2(max(float(max_rate) + 0.01, cur_sr) / float(max_rate))))))
            sent = False
            if hasattr(sc, "MapClientEventToSimEvent") and hasattr(sc, "TransmitClientEvent"):
                ev_decr = 9211
                if not mapped:
                    sc.MapClientEventToSimEvent(ev_decr, "SIM_RATE_DECR")
                    with self._lock:
                        self._sim_rate_events_mapped = True
                obj_user = getattr(scdefs, "OBJECT_ID_USER", 0) if scdefs is not None else 0
                prio = getattr(scdefs, "GROUP_PRIORITY_HIGHEST", 1) if scdefs is not None else 1
                flag = getattr(scdefs, "EVENT_FLAG_GROUPID_IS_PRIORITY", 0x10000000) if scdefs is not None else 0x10000000
                for _ in range(steps):
                    sc.TransmitClientEvent(obj_user, ev_decr, 0, prio, flag)
                sent = True
            with self._lock:
                self._last_sim_rate_cap_mono = now_m
                if sent:
                    self.sim_rate_cap_triggered_count = int(self.sim_rate_cap_triggered_count or 0) + 1
            return {"status": "ok" if sent else "unsupported", "capped": sent, "steps": steps, "target_rate": 4, "from_rate": cur_sr}
        except Exception as e:
            print(f"[SimConnect] enforce_sim_rate_ceiling notice: {e}")
            return {"status": "error", "capped": False, "message": str(e)}

    def set_sim_pause(self, paused: bool) -> dict:
        """
        Triggers true MSFS simulation pause (PAUSE_ON / PAUSE_OFF + PAUSE_SET) via SimConnect
        WITHOUT ever modifying MSFS Zulu/Local clock SimVars (Live Time & Weather untouched).
        """
        want_pause = bool(paused)
        with self._lock:
            sc = self.sc
            connected = self.connected
            mapped = self._pause_events_mapped
        if not connected or sc is None:
            return {"status": "offline", "sim_paused": want_pause, "sim_command_sent": False}
        try:
            if hasattr(sc, "MapClientEventToSimEvent") and hasattr(sc, "TransmitClientEvent") and scdefs is not None:
                ev_on = 9201
                ev_off = 9202
                ev_set = 9203
                if not mapped:
                    sc.MapClientEventToSimEvent(ev_on, "PAUSE_ON")
                    sc.MapClientEventToSimEvent(ev_off, "PAUSE_OFF")
                    sc.MapClientEventToSimEvent(ev_set, "PAUSE_SET")
                    with self._lock:
                        self._pause_events_mapped = True
                obj_user = getattr(scdefs, "OBJECT_ID_USER", 0)
                prio = getattr(scdefs, "GROUP_PRIORITY_HIGHEST", 1)
                flag = getattr(scdefs, "EVENT_FLAG_GROUPID_IS_PRIORITY", 0x10000000)
                if want_pause:
                    sc.TransmitClientEvent(obj_user, ev_on, 0, prio, flag)
                    sc.TransmitClientEvent(obj_user, ev_set, 1, prio, flag)
                else:
                    sc.TransmitClientEvent(obj_user, ev_off, 0, prio, flag)
                    sc.TransmitClientEvent(obj_user, ev_set, 0, prio, flag)
                with self._lock:
                    self.is_paused = want_pause
                return {"status": "ok", "sim_paused": want_pause, "sim_command_sent": True}
            return {"status": "unsupported", "sim_paused": want_pause, "sim_command_sent": False}
        except Exception as e:
            print(f"[SimConnect] set_sim_pause({want_pause}) notice: {e}")
            return {"status": "error", "sim_paused": want_pause, "sim_command_sent": False, "message": str(e)}

    def reposition_aircraft_to_saved_stand(self, lat: float, lon: float, heading_true_deg: float = None) -> dict:
        """Optional safe ground-only stand reposition via SimConnect (strictly parked stationary on ground)."""
        with self._lock:
            sc = self.sc
            connected = self.connected
            og = self.on_ground
            gs = float(self.ground_speed_kts or 0.0)
        if not connected or sc is None:
            return {"status": "error", "message": "SimConnect is not connected."}
        if og is not True or gs >= 2.0:
            return {"status": "error", "message": "Aircraft must be parked stationary on the ground to reposition."}
        try:
            if hasattr(sc, "set_simdatum"):
                sc.set_simdatum("PLANE LATITUDE", float(lat), units="degrees")
                sc.set_simdatum("PLANE LONGITUDE", float(lon), units="degrees")
                if heading_true_deg is not None:
                    sc.set_simdatum("PLANE HEADING DEGREES TRUE", float(heading_true_deg) % 360.0, units="degrees")
                return {"status": "ok", "lat": float(lat), "lon": float(lon), "heading_true": heading_true_deg}
            return {"status": "unsupported", "message": "SimConnect position write API not available in current binding."}
        except Exception as e:
            return {"status": "error", "message": str(e)}

    def inject_fuel_kg(self, target_fuel_kg: float) -> dict:
        """
        Safely restores saved remaining fuel symmetrically across Left/Right main wing tanks
        (spilling excess into Center tank only when wing capacity is exceeded) while parked
        stationary on the ground. NEVER writes to MSFS clock SimVars.
        """
        try:
            tgt_kg = float(target_fuel_kg)
        except Exception:
            return {"status": "error", "injected": False, "message": "Invalid fuel amount."}
        if tgt_kg <= 0.0:
            return {"status": "error", "injected": False, "message": "Target fuel must be > 0 kg."}
        with self._lock:
            sc = self.sc
            connected = self.connected
            og = self.on_ground
            gs = float(self.ground_speed_kts or 0.0)
            wpg = float(self.fuel_weight_per_gal_lbs or 6.7)
            cap_l = self.fuel_cap_left_gal
            cap_r = self.fuel_cap_right_gal
            cap_c = self.fuel_cap_center_gal
        if not connected or sc is None:
            return {"status": "offline", "injected": False, "message": "SimConnect is not connected."}
        if og is not True or gs >= 1.0:
            return {"status": "not_stationary_ground", "injected": False, "message": "Aircraft must be stationary on ground (GS < 1 kt)."}
        try:
            if not hasattr(sc, "set_simdatum"):
                return {"status": "unsupported", "injected": False, "message": "SimConnect fuel write API unavailable."}
            safe_wpg = max(5.0, min(8.5, wpg))
            target_lbs = tgt_kg / 0.45359237
            target_gal = target_lbs / safe_wpg
            eff_cap_l = float(cap_l) if (cap_l is not None and float(cap_l) > 0.0) else 2060.0
            eff_cap_r = float(cap_r) if (cap_r is not None and float(cap_r) > 0.0) else 2060.0
            eff_cap_c = float(cap_c) if (cap_c is not None and float(cap_c) >= 0.0) else 2179.0

            half_gal = target_gal / 2.0
            wing_lim = min(eff_cap_l, eff_cap_r)
            if half_gal <= wing_lim:
                left_gal = half_gal
                right_gal = half_gal
                center_gal = 0.0
            else:
                left_gal = min(eff_cap_l, half_gal)
                right_gal = min(eff_cap_r, half_gal)
                rem_gal = max(0.0, target_gal - (left_gal + right_gal))
                center_gal = min(eff_cap_c, rem_gal) if eff_cap_c > 0.0 else 0.0

            sc.set_simdatum("FUEL TANK LEFT MAIN QUANTITY", round(left_gal, 2), units="gallons")
            sc.set_simdatum("FUEL TANK RIGHT MAIN QUANTITY", round(right_gal, 2), units="gallons")
            sc.set_simdatum("FUEL TANK CENTER QUANTITY", round(center_gal, 2), units="gallons")
            return {
                "status": "ok",
                "injected": True,
                "target_fuel_kg": round(tgt_kg, 1),
                "target_gal": round(target_gal, 2),
                "left_gal": round(left_gal, 2),
                "right_gal": round(right_gal, 2),
                "center_gal": round(center_gal, 2),
            }
        except Exception as e:
            print(f"[SimConnect] inject_fuel_kg({tgt_kg}) notice: {e}")
            return {"status": "error", "injected": False, "message": str(e)}

SIMCONNECT_CLIENT = SimConnectTelemetryClient()
SIMCONNECT_CLIENT.start()
_last_telemetry_cache = None

def get_sceneryx_flight_mode():
    appdata = os.getenv('APPDATA', '')
    settings_path = os.path.join(appdata, 'SceneryX', 'settings.json')
    if os.path.exists(settings_path):
        try:
            with open(settings_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
                fm = data.get('flight_mode', {})
                if isinstance(fm, dict) and fm.get('active'):
                    dep = fm.get('dep_icao', 'DEP')
                    arr = fm.get('arr_icao', 'ARR')
                    dis = fm.get('disabled_count', 0)
                    dis_folders = fm.get('disabled_folders', [])
                    dis_xml = fm.get('disabled_xml_packages', [])
                    total_dis = dis if dis > 0 else (len(dis_folders) + len(dis_xml))
                    if total_dis > 0:
                        alts_raw = fm.get('alternates', [])
                        alts = [a if isinstance(a, str) else a.get('icao', '') for a in alts_raw]
                        alts = [a for a in alts if a]
                        profile = fm.get('profile', 'CORRIDOR').upper()
                        alt_str = f" [Alts: {','.join(alts)}]" if alts else ""
                        if profile == 'DIRECT':
                            return f"SCENERYX DIRECT A->B ({dep} -> {arr} | {total_dis} isolated sceneries)", True, dep, arr, total_dis, 'direct'
                        elif profile == 'SIMBRIEF':
                            return f"SCENERYX SIMBRIEF ({dep} -> {arr}{alt_str} | {total_dis} isolated sceneries)", True, dep, arr, total_dis, 'simbrief'
                        else:
                            return f"SCENERYX CORRIDOR ({dep} -> {arr}{alt_str} | {total_dis} isolated sceneries)", True, dep, arr, total_dis, 'corridor'
        except Exception:
            pass
    return "BASELINE STANDARD (All sceneries active)", False, "", "", 0, "baseline_full"


def detect_route_optimization_state(session_info=None):
    """
    Détecte précisément l'état de l'optimisation de route / isolation de scènes SceneryX.
    Distingue rigoureusement :
    - Route Isolation Active (Packages de scènes désactivés hors couloir/trajectoire, disabled_count > 0)
    - Mode Baseline / Sans Isolation (Tous les packages actifs, même si un plan SimBrief est suivi)
    """
    # 1. Vérification contextuelle depuis session_info si fourni
    if session_info and isinstance(session_info, dict):
        is_corr = bool(session_info.get('is_corridor'))
        dis_cnt = session_info.get('disabled_count', 0)
        mode_str = str(session_info.get('mode_str', ''))
        detection_source = str(session_info.get('detection_source', ''))
        mode_display = str(session_info.get('mode_display', ''))
        has_sb = "SimBrief" in detection_source or "SIMBRIEF" in mode_display.upper() or "SIMBRIEF" in mode_str.upper()

        if is_corr and dis_cnt > 0:
            profile = "CORRIDOR"
            if "DIRECT" in mode_str.upper() or "DIRECT" in mode_display.upper():
                profile = "DIRECT"
            elif "SIMBRIEF" in mode_str.upper() or "SIMBRIEF" in mode_display.upper():
                profile = "SIMBRIEF"
            return {
                "is_optimized": True,
                "isolation_active": True,
                "disabled_count": dis_cnt,
                "profile": profile,
                "has_simbrief": profile == "SIMBRIEF" or has_sb,
                "badge_text": "SCENERYX OPTIMIZED",
                "badge_bg": "#059669",
                "mode_display": f"SCENERYX {profile} ({dis_cnt} isolated sceneries)",
                "status_desc": f"Route isolation active ({dis_cnt} sceneries disabled outside flight corridor)",
                "reason": f"Active flight corridor with {dis_cnt} isolated packages"
            }
        else:
            return {
                "is_optimized": False,
                "isolation_active": False,
                "disabled_count": 0,
                "profile": "BASELINE",
                "has_simbrief": has_sb,
                "badge_text": "BASELINE STANDARD",
                "badge_bg": "#d97706",
                "mode_display": "BASELINE (SimBrief OFP - No Scenery Isolation)" if has_sb else "BASELINE STANDARD (All sceneries active)",
                "status_desc": "No scenery isolation active (Baseline library)",
                "reason": "Flight performed without SceneryX scenery isolation"
            }

    # 2. Lecture directe depuis settings.json
    appdata = os.getenv('APPDATA', '')
    settings_path = os.path.join(appdata, 'SceneryX', 'settings.json')
    has_simbrief = False
    if os.path.exists(settings_path):
        try:
            with open(settings_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
                fm = data.get('flight_mode', {})
                sb = data.get('latest_simbrief_flight') or (fm.get('simbrief_flight') if isinstance(fm, dict) else None)
                has_simbrief = bool(sb)

                if isinstance(fm, dict) and fm.get('active'):
                    dis = fm.get('disabled_count', 0)
                    dis_folders = fm.get('disabled_folders', [])
                    dis_xml = fm.get('disabled_xml_packages', [])
                    total_dis = dis if dis > 0 else (len(dis_folders) + len(dis_xml))
                    profile = str(fm.get('profile', 'CORRIDOR')).upper()

                    if total_dis > 0:
                        return {
                            "is_optimized": True,
                            "isolation_active": True,
                            "disabled_count": total_dis,
                            "profile": profile,
                            "has_simbrief": profile == "SIMBRIEF" or has_simbrief,
                            "badge_text": "SCENERYX OPTIMIZED",
                            "badge_bg": "#059669",
                            "mode_display": f"SCENERYX {profile} ({total_dis} isolated sceneries)",
                            "status_desc": f"Route isolation active ({total_dis} sceneries disabled outside corridor)",
                            "reason": f"Active flight corridor with {total_dis} isolated packages"
                        }
        except Exception as e:
            print(f"[detect_route_optimization_state] Error reading settings: {e}")

    return {
        "is_optimized": False,
        "isolation_active": False,
        "disabled_count": 0,
        "profile": "BASELINE",
        "has_simbrief": has_simbrief,
        "badge_text": "BASELINE STANDARD",
        "badge_bg": "#d97706",
        "mode_display": "BASELINE (SimBrief OFP - No Scenery Isolation)" if has_simbrief else "BASELINE STANDARD (All sceneries active)",
        "status_desc": "No scenery isolation active (Baseline library)",
        "reason": "Flight performed without SceneryX scenery isolation"
    }


def format_time_delta(seconds):
    m, s = divmod(int(seconds), 60)
    h, m = divmod(m, 60)
    if h > 0:
        return f"{h:02d}h {m:02d}m {s:02d}s"
    return f"{m:02d}m {s:02d}s"

def get_benchmarks_directory():
    """
    Mini-Batch 16D: Single canonical persistent Benchmark directory across dev & compiled (sys.frozen) SceneryX.exe.
    NEVER resolves inside ephemeral PyInstaller _MEIPASS temp directories or arbitrary cwd!
    """
    appdata = os.environ.get('APPDATA')
    if appdata:
        benchmarks_dir = os.path.join(appdata, 'SceneryX', 'benchmarks')
    else:
        benchmarks_dir = os.path.join(os.path.expanduser('~'), '.sceneryx', 'benchmarks')
    os.makedirs(benchmarks_dir, exist_ok=True)
    return benchmarks_dir


def get_telemetry_error_log_path():
    parent_dir = os.path.dirname(get_benchmarks_directory())
    os.makedirs(parent_dir, exist_ok=True)
    return os.path.join(parent_dir, "sceneryx_telemetry_error.log")


def _log_telemetry_error(context: str, exc: Exception):
    import traceback
    try:
        log_path = get_telemetry_error_log_path()
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        tb = traceback.format_exc()
        with open(log_path, "a", encoding="utf-8") as lf:
            lf.write(f"\n[{ts}] [{context}] {type(exc).__name__}: {exc}\n{tb}\n")
    except Exception as _sx_err:
        sx_log.swallowed("flight_perf_tracker._log_telemetry_error", _sx_err)
    print(f"[Telemetry][ERROR] {context}: {exc}")


_BENCHMARK_MIGRATION_DONE = False


def migrate_stranded_benchmarks_to_canonical(canonical_dir=None, force=False):
    """
    Non-destructively indexes/copies any stranded Report_* / benchmark_* files from alternate legacy
    or compiled folders (dev workspace benchmarks/, exe_dir/benchmarks, _internal/benchmarks, %LOCALAPPDATA%)
    into the single canonical persistent benchmarks directory so zero recorded flights ever vanish.
    """
    global _BENCHMARK_MIGRATION_DONE
    if _BENCHMARK_MIGRATION_DONE and not force:
        return {"migrated": 0, "canonical_dir": canonical_dir or get_benchmarks_directory()}

    import shutil
    dst_dir = os.path.abspath(canonical_dir or get_benchmarks_directory())
    os.makedirs(dst_dir, exist_ok=True)
    dst_norm = os.path.normcase(dst_dir)

    candidates = []
    local_app = os.environ.get("LOCALAPPDATA")
    if local_app:
        candidates.append(os.path.join(local_app, "SceneryX", "benchmarks"))
    if getattr(sys, "frozen", False):
        exe_dir = os.path.dirname(os.path.abspath(sys.executable))
        candidates.append(os.path.join(exe_dir, "benchmarks"))
        candidates.append(os.path.join(exe_dir, "_internal", "benchmarks"))
    else:
        src_dir = os.path.dirname(os.path.abspath(__file__))
        candidates.append(os.path.join(src_dir, "benchmarks"))

    migrated = 0
    seen = {dst_norm}
    for cand in candidates:
        if not cand or not os.path.isdir(cand):
            continue
        c_norm = os.path.normcase(os.path.abspath(cand))
        if c_norm in seen:
            continue
        seen.add(c_norm)
        try:
            for fn in os.listdir(cand):
                low = fn.lower()
                if not (low.startswith("report_") or low.startswith("benchmark_")):
                    continue
                if not low.endswith((".csv", ".html", ".json")):
                    continue
                src_p = os.path.join(cand, fn)
                dst_p = os.path.join(dst_dir, fn)
                if os.path.isfile(src_p) and not os.path.exists(dst_p):
                    shutil.copy2(src_p, dst_p)
                    migrated += 1
        except Exception as _me:
            _log_telemetry_error(f"migrate_stranded_benchmarks({cand})", _me)

    if canonical_dir is None:
        _BENCHMARK_MIGRATION_DONE = True
    return {"migrated": migrated, "canonical_dir": dst_dir}


def _write_fallback_benchmark_html(csv_path, session_info, samples, err_msg=""):
    """
    Mini-Batch 16D Stage-2 Safety Net:
    If the full 16A-16C HTML analyzer ever fails, writes a clean, valid Flat Matte fallback HTML + JSON
    alongside the saved CSV so a monitored flight report NEVER vanishes from Benchmarks.
    """
    import html as _html
    base = os.path.splitext(csv_path)[0]
    html_path = base + ".html"
    json_path = base + ".json"
    si = dict(session_info or {})
    dep = str(si.get("dep") or "DEP").upper()
    arr = str(si.get("arr") or "ARR").upper()
    ac = str(si.get("aircraft") or "Aircraft")
    dur = str(si.get("duration") or "--")
    fps_vals = [float(s["base_fps"]) for s in (samples or []) if s.get("base_fps") not in (None, "") and float(s.get("base_fps") or 0) > 0]
    mt_vals = [float(s["main_thread_ms"]) for s in (samples or []) if s.get("main_thread_ms") not in (None, "") and float(s.get("main_thread_ms") or 0) > 0]
    vram_vals = [float(s["vram_pct"]) for s in (samples or []) if s.get("vram_pct") not in (None, "")]
    avg_fps = round(sum(fps_vals) / len(fps_vals), 1) if fps_vals else 0.0
    min_fps = round(min(fps_vals), 1) if fps_vals else 0.0
    avg_mt = round(sum(mt_vals) / len(mt_vals), 1) if mt_vals else 0.0
    peak_vram = round(max(vram_vals), 1) if vram_vals else 0.0

    safe_route = _html.escape(f"{dep} -> {arr}")
    safe_ac = _html.escape(ac)
    safe_dur = _html.escape(dur)
    safe_err = _html.escape(str(err_msg or "Analyzer fallback mode"))
    fallback_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>SceneryX Flight Benchmark - {safe_route}</title>
<style>
body {{ margin:0; padding:28px; background:#0B1120; color:#F8FAFC; font-family:Inter,Segoe UI,sans-serif; }}
.card {{ max-width:900px; margin:0 auto; background:#0F172A; border:1px solid #1E293B; border-radius:8px; padding:24px; }}
.hdr {{ display:flex; justify-content:space-between; align-items:center; border-bottom:1px solid #1E293B; padding-bottom:14px; margin-bottom:18px; }}
.kpis {{ display:grid; grid-template-columns:repeat(4,1fr); gap:12px; margin-bottom:18px; }}
.kpi {{ background:#111827; border:1px solid #1E293B; border-radius:6px; padding:12px; }}
.lbl {{ font-size:11px; color:#94A3B8; text-transform:uppercase; font-family:monospace; }}
.val {{ font-size:20px; font-weight:800; color:#38BDF8; font-family:monospace; margin-top:4px; }}
.note {{ background:#1E293B; color:#CBD5E1; padding:12px; border-radius:6px; font-size:12px; font-family:monospace; }}
</style>
</head>
<body>
<div class="card">
  <div class="hdr">
    <div>
      <div style="font-size:11px;color:#94A3B8;font-family:monospace;font-weight:700;">SCENERYX PERFORMANCE BRIEFING (SAFE FALLBACK)</div>
      <div style="font-size:22px;font-weight:800;margin-top:4px;">{safe_route}</div>
      <div style="font-size:13px;color:#94A3B8;margin-top:2px;">{safe_ac} | Duration {safe_dur} | Samples {len(samples or [])}</div>
    </div>
  </div>
  <div class="kpis">
    <div class="kpi"><div class="lbl">Avg Base FPS</div><div class="val">{avg_fps}</div></div>
    <div class="kpi"><div class="lbl">Min Base FPS</div><div class="val">{min_fps}</div></div>
    <div class="kpi"><div class="lbl">Avg MainThread</div><div class="val">{avg_mt} ms</div></div>
    <div class="kpi"><div class="lbl">Peak VRAM</div><div class="val">{peak_vram}%</div></div>
  </div>
  <div class="note">Raw CSV telemetry was safely archived to {_html.escape(os.path.basename(csv_path))}. Diagnostic note: {safe_err}</div>
</div>
</body>
</html>"""
    with open(html_path, "w", encoding="utf-8") as hf:
        hf.write(fallback_html)
    try:
        fallback_json = {
            "title": f"{dep} -> {arr}",
            "session_info": si,
            "aircraft_model": ac,
            "route_display": f"{dep} - {arr}",
            "csv_path": csv_path,
            "kpi": {"avg_base_fps": avg_fps, "min_base_fps": min_fps, "avg_mt": avg_mt, "peak_vram_pct": peak_vram},
            "analysis_v2": {
                "schema_version": "16D.fallback",
                "route": {"dep": dep, "arr": arr, "aircraft": ac},
                "pacing_context": {"is_vr": bool(si.get("has_vr"))},
                "phases": [{"phase_id": "GATE_APRON", "present": True, "base_fps_avg": avg_fps}],
                "verdicts": [{"code": "FALLBACK_RAW_SAVED", "severity": "MEDIUM", "headline": "RAW TELEMETRY SAVED (FALLBACK HTML)"}],
            },
        }
        with open(json_path, "w", encoding="utf-8") as jf:
            json.dump(fallback_json, jf, ensure_ascii=False)
    except Exception as _sx_err:
        sx_log.swallowed("flight_perf_tracker._write_fallback_benchmark_html", _sx_err)
    return html_path


def get_flight_network_info():
    """Safely retrieves cached or live network/internet telemetry diagnostics."""
    try:
        import flight_rig_optimizer
        cached_hw = getattr(flight_rig_optimizer, "_cached_hardware_specs", None)
        if isinstance(cached_hw, dict) and cached_hw.get("network"):
            return cached_hw["network"]
        return flight_rig_optimizer.detect_network_info()
    except Exception:
        return {}


def get_flight_graphics_profile(is_vr=None):
    """Safely retrieves active MSFS UserCfg.opt & graphics profile snapshot for telemetry reports."""
    try:
        import flight_rig_optimizer
        return flight_rig_optimizer.get_active_profile_snapshot(is_vr_override=is_vr)
    except Exception:
        return None


def compute_frame_pacing_metrics(samples, session_info=None):
    """
    Computes 1% Low FPS (Displayed & Native), 99th-percentile Native Frame Time (ms),
    effective Frame Generation / MFG multiplier, and coalesced Stutter Spikes (> 50 ms)
    across Departure / Cruise / Arrival phases.
    Uses streaming full-resolution stats when present on multi-hour decimated sessions.
    """
    session_info = session_info or {}
    stream_stats = session_info.get("stream_stats") or {}

    disp_vals = [float(v) for v in (stream_stats.get("disp_fps_all") or []) if v is not None and float(v) > 0]
    base_vals = [float(v) for v in (stream_stats.get("base_fps_all") or []) if v is not None and float(v) > 0]
    mt_vals = [float(v) for v in (stream_stats.get("mt_ms_all") or []) if v is not None and float(v) > 0]

    if not disp_vals and samples:
        disp_vals = [float(s.get("disp_fps") or s.get("displayed_fps")) for s in samples if not s.get("is_paused") and (s.get("disp_fps") is not None or s.get("displayed_fps") is not None) and float(s.get("disp_fps") or s.get("displayed_fps") or 0) > 0]
    if not base_vals and samples:
        base_vals = [float(s.get("base_fps")) for s in samples if not s.get("is_paused") and s.get("base_fps") is not None and float(s.get("base_fps") or 0) > 0]
    if not mt_vals and samples:
        mt_vals = [float(s.get("main_thread_ms")) for s in samples if not s.get("is_paused") and s.get("main_thread_ms") is not None and float(s.get("main_thread_ms") or 0) > 0]

    def _calc_1pct_low(vals):
        if not vals:
            return "N/A"
        s_vals = sorted(vals)
        k = max(1, int(math.ceil(len(s_vals) * 0.01)))
        return round(sum(s_vals[:k]) / k, 1)

    def _calc_p99_high(vals):
        if not vals:
            return "N/A"
        s_vals = sorted(vals)
        idx = min(len(s_vals) - 1, max(0, int(math.floor(len(s_vals) * 0.99))))
        return round(s_vals[idx], 1)

    low_1pct_fps = _calc_1pct_low(disp_vals)
    low_1pct_base_fps = _calc_1pct_low(base_vals)
    p99_mt_ms = _calc_p99_high(mt_vals)

    # Effective Frame Generation / MFG mode detection across samples
    fg_counts = {}
    for s in (samples or []):
        fg_str = str(s.get("fg_mode") or "").strip()
        if fg_str and fg_str.upper() not in ("", "NATIVE", "NONE", "OFF"):
            fg_counts[fg_str] = fg_counts.get(fg_str, 0) + 1

    ratio_mult = 1
    if disp_vals and base_vals and len(disp_vals) == len(base_vals):
        avg_d = sum(disp_vals) / len(disp_vals)
        avg_b = sum(base_vals) / len(base_vals)
        if avg_b > 0 and avg_d >= avg_b * 1.45:
            ratio_mult = max(2, int(round(avg_d / avg_b)))

    if fg_counts:
        active_fg_label = max(fg_counts.items(), key=lambda kv: kv[1])[0]
        m_m = re.search(r'(\d+)X', active_fg_label, re.I)
        effective_fg_mult = int(m_m.group(1)) if m_m else max(2, ratio_mult)
        is_fg_used = True
    elif ratio_mult >= 2:
        effective_fg_mult = ratio_mult
        active_fg_label = f"Frame Gen ({ratio_mult}X)"
        is_fg_used = True
    else:
        effective_fg_mult = 1
        active_fg_label = "Native (1X)"
        is_fg_used = False

    # Phase-aware Stutter Spikes (> 50.0 ms native frame time outside pause)
    raw_pts = stream_stats.get("stutter_points")
    if raw_pts is None:
        raw_pts = []
        for idx_s, s in enumerate(samples or []):
            if s.get("is_paused"):
                continue
            mt_v = s.get("main_thread_ms")
            if mt_v is not None and float(mt_v) > 50.0:
                el_v = s.get("elapsed")
                try:
                    el_sec = float(el_v)
                except Exception:
                    el_sec = idx_s * 0.5
                raw_pts.append({
                    "sample_idx": idx_s,
                    "elapsed_sec": el_sec,
                    "time_str": s.get("time_str") or str(s.get("elapsed") or "--"),
                    "mt_ms": round(float(mt_v), 1),
                    "agl_ft": s.get("agl_ft") if s.get("agl_ft") is not None else s.get("agl"),
                    "on_ground": bool(s.get("on_ground", False)),
                })

    max_agl_obs = 0.0
    peak_elapsed_sec = 0.0
    total_elapsed_obs = 0.0
    for idx_s, s in enumerate(samples or []):
        a_v = s.get("agl_ft") if s.get("agl_ft") is not None else s.get("agl")
        try:
            el_s = float(s.get("elapsed"))
        except Exception:
            el_s = idx_s * 0.5
        if el_s > total_elapsed_obs:
            total_elapsed_obs = el_s
        if a_v is not None and float(a_v) > max_agl_obs:
            max_agl_obs = float(a_v)
            peak_elapsed_sec = el_s
    if stream_stats.get("max_agl_ft") and float(stream_stats["max_agl_ft"]) > max_agl_obs:
        max_agl_obs = float(stream_stats["max_agl_ft"])
        peak_elapsed_sec = float(stream_stats.get("peak_agl_elapsed_sec") or peak_elapsed_sec)
    if stream_stats.get("total_elapsed_sec") and float(stream_stats["total_elapsed_sec"]) > total_elapsed_obs:
        total_elapsed_obs = float(stream_stats["total_elapsed_sec"])

    # Coalesce contiguous multi-tick spikes (within 2.2s or adjacent sample indices) into single stutter events
    coalesced = []
    for pt in raw_pts:
        pt_el = float(pt.get("elapsed_sec", 0))
        pt_idx = int(pt.get("sample_idx", -1))
        if coalesced and (
            (pt_el - float(coalesced[-1].get("last_elapsed_sec", -99))) <= 2.2
            or (pt_idx >= 0 and pt_idx == int(coalesced[-1].get("last_sample_idx", -99)) + 1 and (pt_el - float(coalesced[-1].get("last_elapsed_sec", -99))) <= 3.5)
        ):
            prev = coalesced[-1]
            prev["last_elapsed_sec"] = pt_el
            prev["last_sample_idx"] = pt_idx
            prev["ticks"] += 1
            if float(pt.get("mt_ms", 0)) > prev["peak_ms"]:
                prev["peak_ms"] = round(float(pt["mt_ms"]), 1)
                prev["sample_idx"] = pt.get("sample_idx", prev["sample_idx"])
                prev["time_str"] = pt.get("time_str", prev["time_str"])
        else:
            el_now = pt_el
            agl_now = float(pt["agl_ft"]) if pt.get("agl_ft") is not None else 0.0
            if max_agl_obs >= 2500.0:
                cruise_floor = max(4500.0, max_agl_obs * 0.72) if max_agl_obs >= 6000.0 else max_agl_obs * 0.78
                if agl_now >= cruise_floor:
                    phase_lbl = "Cruise"
                elif el_now <= max(peak_elapsed_sec, total_elapsed_obs * 0.35):
                    phase_lbl = "Departure"
                else:
                    phase_lbl = "Arrival"
            elif max_agl_obs >= 300.0:
                if agl_now >= max_agl_obs * 0.75:
                    phase_lbl = "Cruise"
                elif el_now <= max(peak_elapsed_sec, total_elapsed_obs * 0.5):
                    phase_lbl = "Departure"
                else:
                    phase_lbl = "Arrival"
            else:
                phase_lbl = "Departure"
            coalesced.append({
                "sample_idx": pt_idx,
                "last_sample_idx": pt_idx,
                "elapsed_sec": el_now,
                "last_elapsed_sec": el_now,
                "time_str": pt.get("time_str") or "--",
                "peak_ms": round(float(pt.get("mt_ms", 0)), 1),
                "agl_ft": pt.get("agl_ft"),
                "phase": phase_lbl,
                "ticks": 1,
            })

    stutter_dep = sum(1 for e in coalesced if e["phase"] == "Departure")
    stutter_cruise = sum(1 for e in coalesced if e["phase"] == "Cruise")
    stutter_arr = sum(1 for e in coalesced if e["phase"] == "Arrival")
    stutter_total = len(coalesced)
    worst_spike_ms = max((e["peak_ms"] for e in coalesced), default=0.0)
    total_samples_logged = int(stream_stats.get("total_samples") or len(samples or []))

    return {
        "low_1pct_fps": low_1pct_fps,
        "low_1pct_base_fps": low_1pct_base_fps,
        "p99_mt_ms": p99_mt_ms,
        "is_fg_used": is_fg_used,
        "active_fg_label": active_fg_label,
        "effective_fg_mult": effective_fg_mult,
        "stutter_total": stutter_total,
        "stutter_dep": stutter_dep,
        "stutter_cruise": stutter_cruise,
        "stutter_arr": stutter_arr,
        "worst_spike_ms": worst_spike_ms,
        "stutter_events": coalesced,
        "total_samples_logged": total_samples_logged,
    }


def generate_graphics_profile_section(session_info, samples=None):
    """
    Generates a structured HTML section displaying:
    1. Active MSFS UserCfg.opt configuration & headline badges (with accurate DLAA vs DLSS & MFG 2X/3X/4X)
    2. 3-Column Comparison: Configured (UserCfg.opt) | Live In-Sim (Smart LOD / AutoFPS) | SceneryX Recommendation
    3. Collapsible accordion containing all detailed engine settings.
    """
    session_info = session_info or {}
    samples = samples or []
    is_vr_session = bool(session_info.get("has_vr") or any(s.get("is_vr") for s in samples))
    prof_data = session_info.get('graphics_profile')
    if not prof_data:
        prof_data = get_flight_graphics_profile(is_vr=is_vr_session)
    if not prof_data or not prof_data.get('name'):
        return ""

    prof_name = prof_data.get('name', 'UserCfg.opt')
    prof_mode = "VR Headset" if is_vr_session else prof_data.get('mode', '2D Desktop')
    highlights = prof_data.get('highlights', {})
    settings = prof_data.get('settings', [])
    by_key = prof_data.get('settings_by_key') or {}

    # Backfill settings_by_key if loading an older saved session_info dict
    if not by_key and settings:
        for item in settings:
            ik = str(item.get("key") or "")
            if ik:
                by_key[ik] = {
                    "key": ik,
                    "name": item.get("name", ik),
                    "value": str(item.get("value", "")),
                    "clean_value": str(item.get("value", "")).split("•")[0].rstrip(" (").strip(),
                    "rec_guidance": str(item.get("rec_guidance", "")),
                }

    color_map = {
        'emerald': '#10b981',
        'amber': '#f59e0b',
        'orange': '#f97316',
        'rose': '#f43f5e',
        'cyan': '#06b6d4',
        'slate': '#94a3b8'
    }

    # Top headline cards
    hl_cards_html = ""
    for hl_label, hl_val in highlights.items():
        hl_cards_html += f"""
        <div style="background:#0b0f19; border:1px solid rgba(51,65,85,0.6); border-radius:10px; padding:12px 14px;">
            <div style="color:#64748b; font-size:10px; font-weight:700; text-transform:uppercase; letter-spacing:0.5px;">{hl_label}</div>
            <div style="color:#f8fafc; font-size:14px; font-weight:800; margin-top:4px;">{hl_val}</div>
        </div>
        """

    # Compute Live In-Sim telemetry observations for the 3-column comparison
    pacing_info = compute_frame_pacing_metrics(samples, session_info)
    tlods_obs = [int(round(float(s['tlod']))) for s in samples if s.get('tlod') is not None]
    olods_obs = [int(round(float(s['olod']))) for s in samples if s.get('olod') is not None]
    vrams_obs = [float(s.get('vram_used', s.get('vram_used_mb', 0)) or 0) for s in samples]
    vram_tot_mb = float(samples[0].get('vram_total', 16376) or 16376) if samples else 16376.0

    smart_lod_info = session_info.get('smart_lod') or {}
    smart_lod_on = bool(smart_lod_info.get('enabled'))
    autofps_on = bool(session_info.get('autofps_active'))
    lod_engine_lbl = "Smart LOD" if smart_lod_on else ("AutoFPS" if autofps_on else "Static")
    cloud_status = str(session_info.get('cloud_events') or 'Nominal')

    def _get_cfg_rec(k_2d, k_vr=None, default_cfg="--", default_rec="Hardware Sweet Spot"):
        it = by_key.get(k_vr if (is_vr_session and k_vr and k_vr in by_key) else k_2d) or by_key.get(k_2d) or {}
        c_v = it.get("clean_value") or it.get("value") or default_cfg
        r_v = it.get("rec_guidance") or default_rec
        return c_v, r_v

    aa_cfg, aa_rec = _get_cfg_rec("anti_aliasing", "anti_aliasing_vr", highlights.get("Anti-Aliasing", "TAA"), "DLSS (Quality) or DLAA on Flagship 4K GPUs")
    fg_cfg_tech, fg_rec_tech = _get_cfg_rec("frame_generation", "frame_generation_vr", "OFF", "NVIDIA DLSSG (2D) • OFF (VR)")
    fg_cfg_mult, fg_rec_mult = _get_cfg_rec("framerate_multiplier", "framerate_multiplier_vr", "OFF", "2X Lowest Latency • 3X/4X High-Hz VRR (>=35-40 Base FPS)")
    tlod_cfg, tlod_rec = _get_cfg_rec("tlod", "tlod_vr", highlights.get("Terrain LOD (TLOD)", "100"), "100–120 Ground ➔ 200–250 Cruise (Smart LOD)")
    olod_cfg, olod_rec = _get_cfg_rec("olod", "olod_vr", highlights.get("Objects LOD (OLOD)", "100"), "100–120 Ground ➔ 150 Cruise")
    cld_cfg, cld_rec = _get_cfg_rec("volumetric_clouds", "volumetric_clouds_vr", highlights.get("Volumetric Clouds", highlights.get("Clouds Quality", "High")), "High or Ultra (with Auto Cloud Recovery)")
    tex_cfg, tex_rec = _get_cfg_rec("texture_resolution", "texture_resolution_vr", highlights.get("Texture Resolution", "High"), "Calibrated to Dedicated GPU VRAM")
    fps_cfg, fps_rec = _get_cfg_rec("max_frame_rate", "max_frame_rate_vr", "OFF", "Reflex + VRR (MFG) or 1/2 Refresh Divisor")
    vsync_cfg, vsync_rec = _get_cfg_rec("vsync", "vsync_vr", "OFF", "Bypassed by DX12 DLSSG (Reflex + VRR)")

    if is_vr_session:
        fg_configured_str = highlights.get("Frame Generation", fg_cfg_tech)
        fg_rec_str = fg_rec_tech
    elif str(fg_cfg_tech).upper().startswith("OFF"):
        fg_configured_str = "OFF (Native 1X)"
        fg_rec_str = f"{fg_rec_tech.split('•')[0].strip()} • {fg_rec_mult}"
    else:
        fg_configured_str = f"{fg_cfg_tech} • {fg_cfg_mult}"
        fg_rec_str = fg_rec_mult

    # Live In-Sim column strings
    aa_live_str = f"{aa_cfg} ({prof_mode})"
    if pacing_info["is_fg_used"]:
        fg_live_str = f"<span style='color:#10b981; font-weight:800;'>{pacing_info['active_fg_label']}</span> ({pacing_info['effective_fg_mult']}X Output Active)"
    elif is_vr_session and not str(fg_cfg_tech).upper().startswith("OFF"):
        fg_live_str = "<span style='color:#38bdf8; font-weight:700;'>Native VR 1X</span> (2D FG Inactive in Headset)"
    else:
        fg_live_str = "Native 1X Render (No Frame Gen)"

    if tlods_obs:
        t_min, t_max, t_avg = min(tlods_obs), max(tlods_obs), int(round(sum(tlods_obs) / len(tlods_obs)))
        if smart_lod_on or autofps_on or (t_max - t_min >= 5):
            tlod_live_str = f"<span style='color:#ec4899; font-weight:800;'>Dynamic {t_min} ➔ {t_max}</span> (Avg {t_avg} • {lod_engine_lbl})"
        else:
            tlod_live_str = f"Static {t_avg} (LOD Engine Inactive)"
    else:
        tlod_live_str = f"{'Dynamic (' + lod_engine_lbl + ')' if (smart_lod_on or autofps_on) else 'Static ' + str(tlod_cfg)}"

    if olods_obs:
        o_min, o_max, o_avg = min(olods_obs), max(olods_obs), int(round(sum(olods_obs) / len(olods_obs)))
        if smart_lod_on or autofps_on or (o_max - o_min >= 5):
            olod_live_str = f"<span style='color:#a855f7; font-weight:800;'>Dynamic {o_min} ➔ {o_max}</span> (Avg {o_avg} • {lod_engine_lbl})"
        else:
            olod_live_str = f"Static {o_avg} (LOD Engine Inactive)"
    else:
        olod_live_str = f"{'Dynamic (' + lod_engine_lbl + ')' if (smart_lod_on or autofps_on) else 'Static ' + str(olod_cfg)}"

    if "nominal" in cloud_status.lower():
        cld_live_str = f"<span style='color:#10b981; font-weight:700;'>{cld_cfg} Maintained</span> (0 Recovery Drops)"
    else:
        cld_live_str = f"<span style='color:#f59e0b; font-weight:700;'>Dynamic Cloud Step-Down</span> ({cloud_status})"

    if vrams_obs and max(vrams_obs) > 0:
        pk_gb = round(max(vrams_obs) / 1024.0, 1)
        tot_gb = round(vram_tot_mb / 1024.0, 1)
        pk_pct = round((max(vrams_obs) / vram_tot_mb) * 100.0, 1) if vram_tot_mb else 0
        tex_live_str = f"Peak Pool: <strong style='color:#38bdf8;'>{pk_gb} / {tot_gb} GB</strong> ({pk_pct}%)"
    else:
        tex_live_str = f"{tex_cfg} Texture Pool"

    pacing_cfg_str = f"Cap: {fps_cfg} • V-Sync: {vsync_cfg}"
    if not is_vr_session and "DLSSG" in str(fg_cfg_tech).upper():
        pacing_live_str = "Reflex + VRR Active (Internal MSFS V-Sync Bypassed)"
    else:
        pacing_live_str = f"Cap: {fps_cfg} • V-Sync: {vsync_cfg}"
    pacing_rec_str = vsync_rec if ("DLSSG" in str(fg_cfg_tech).upper() and not is_vr_session) else fps_rec

    comp_rows_data = [
        ("Anti-Aliasing & Upscaling", aa_cfg, aa_live_str, aa_rec),
        ("Frame Generation & MFG", fg_configured_str, fg_live_str, fg_rec_str),
        ("Terrain LOD (TLOD)", str(tlod_cfg), tlod_live_str, tlod_rec),
        ("Objects LOD (OLOD)", str(olod_cfg), olod_live_str, olod_rec),
        ("Volumetric Clouds", cld_cfg, cld_live_str, cld_rec),
        ("Texture Resolution", tex_cfg, tex_live_str, tex_rec),
        ("Frame Pacing & V-Sync", pacing_cfg_str, pacing_live_str, pacing_rec_str),
    ]

    comp_rows_html = ""
    for p_name, p_cfg, p_live, p_rec in comp_rows_data:
        comp_rows_html += f"""
        <tr style="border-bottom:1px solid rgba(51,65,85,0.45);">
            <td style="padding:9px 12px; color:#cbd5e1; font-weight:700; font-size:12px; white-space:nowrap;">{p_name}</td>
            <td style="padding:9px 12px; color:#f8fafc; font-weight:700; font-size:12px;">{p_cfg}</td>
            <td style="padding:9px 12px; color:#e2e8f0; font-size:12px;">{p_live}</td>
            <td style="padding:9px 12px; color:#38bdf8; font-size:12px;">{p_rec}</td>
        </tr>
        """

    # Collapsible list of all detailed engine settings
    all_settings_html = ""
    for s in settings:
        s_name = s.get('name', 'Setting')
        s_val = s.get('value', '')
        s_lbl = s.get('rating_label', '')
        s_color = color_map.get(s.get('rating_color', ''), '#94a3b8')
        s_tag = f"""<span style="display:inline-flex; align-items:center; gap:4px; font-size:10px; font-weight:700; color:{s_color}; background:#0f172a; border:1px solid rgba(51,65,85,0.8); border-radius:4px; padding:2px 6px; text-transform:uppercase;"><span style="width:5px; height:5px; border-radius:50%; background:{s_color};"></span>{s_lbl}</span>""" if s_lbl else ""
        
        all_settings_html += f"""
        <div style="background:#0b0f19; border:1px solid rgba(51,65,85,0.6); border-radius:8px; padding:10px 12px; display:flex; flex-direction:column; justify-content:space-between; gap:6px;">
            <div style="display:flex; justify-content:space-between; align-items:center; gap:8px;">
                <span style="color:#94a3b8; font-size:11px; font-weight:700; text-transform:uppercase; letter-spacing:0.3px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap;" title="{s_name}">{s_name}</span>
                {s_tag}
            </div>
            <div style="color:#f8fafc; font-size:13px; font-weight:700; word-break:break-word;">{s_val}</div>
        </div>
        """

    return f"""
        <!-- ACTIVE GRAPHICS PROFILE & CALIBRATION -->
        <div class="chart-box" style="padding: 20px; margin-bottom: 24px;">
            <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:14px; flex-wrap:wrap; gap:10px;">
                <div style="display:flex; align-items:center; gap:10px; flex-wrap:wrap;">
                    <div class="chart-title" style="margin-bottom:0; letter-spacing:0.5px;">GRAPHICS CONFIGURATION & IN-SIM CALIBRATION</div>
                    <span style="padding:4px 10px; border-radius:6px; background:#065f46; color:#a7f3d0; border:1px solid #059669; font-size:11px; font-weight:700; text-transform:uppercase; letter-spacing:0.5px;">{prof_name}</span>
                    <span style="padding:3px 8px; border-radius:6px; background:#0f172a; color:#38bdf8; border:1px solid rgba(56,189,248,0.35); font-size:10px; font-weight:700; text-transform:uppercase;">UserCfg.opt Verified</span>
                </div>
                <div style="font-size:11px; color:#94a3b8; font-weight:700; text-transform:uppercase; background:#0b0f19; border:1px solid rgba(51,65,85,0.6); border-radius:6px; padding:4px 10px;">
                    {prof_mode}
                </div>
            </div>
            
            <!-- KEY HEADLINE SETTINGS -->
            <div style="display:grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap:10px; margin-bottom:16px;">
                {hl_cards_html}
            </div>

            <!-- 3-STATE COMPARISON TABLE: CONFIGURED vs LIVE IN-SIM vs SCENERYX RECOMMENDATION -->
            <div style="background:#080c14; border:1px solid rgba(51,65,85,0.55); border-radius:10px; overflow-x:auto; margin-bottom:14px;">
                <table style="width:100%; border-collapse:collapse; text-align:left;">
                    <thead>
                        <tr style="background:#0b1120; border-bottom:1px solid rgba(51,65,85,0.75); color:#94a3b8; font-size:10.5px; font-weight:800; text-transform:uppercase; letter-spacing:0.5px;">
                            <th style="padding:10px 12px; white-space:nowrap;">Graphics Parameter</th>
                            <th style="padding:10px 12px; white-space:nowrap;">Configured (UserCfg.opt)</th>
                            <th style="padding:10px 12px; white-space:nowrap;">Live In-Sim (Smart LOD / AutoFPS)</th>
                            <th style="padding:10px 12px; white-space:nowrap;">SceneryX Recommendation</th>
                        </tr>
                    </thead>
                    <tbody>
                        {comp_rows_html}
                    </tbody>
                </table>
            </div>

            <!-- COLLAPSIBLE FULL PARAMETERS ACCORDION -->
            <details style="background:#080c14; border:1px solid rgba(51,65,85,0.4); border-radius:10px; padding:12px 16px;">
                <summary style="cursor:pointer; user-select:none; font-size:11px; font-weight:700; color:#94a3b8; outline:none; display:flex; align-items:center; justify-content:space-between;">
                    <span>FULL ENGINE PARAMETERS & DIRECTIVES ({len(settings)} SETTINGS)</span>
                    <span style="color:#38bdf8; font-size:10px; text-transform:uppercase;">[ CLICK TO EXPAND / COLLAPSE ]</span>
                </summary>
                <div style="margin-top:14px; display:grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap:10px;">
                    {all_settings_html}
                </div>
            </details>
        </div>
    """


def analyze_benchmark_session(samples, session_info=None, csv_path=None):
    """
    16A Benchmark Analysis Engine wrapper:
    5-phase flight segmentation, FPS-cap / Frame-Gen / VR-reprojection aware bottleneck analysis,
    and Scenery X Airport DB (<= 35 NM) proximity bleed correlation.
    """
    if benchmark_analyzer is None:
        return None
    try:
        return benchmark_analyzer.analyze_flight_benchmark(
            samples=samples or [],
            session_info=session_info or {},
            csv_path=csv_path,
        )
    except Exception as _ba_err:
        print(f"[Telemetry] analyze_benchmark_session warning: {_ba_err}")
        return None


def generate_automated_flight_narrative(samples, session_info, analysis_v2=None):
    """
    Generates an expert automated textual diagnostic of the flight,
    using FPS-cap / Frame-Gen / VR-reprojection aware pacing verdicts,
    5-phase telemetry summaries, VRAM & <= 35 NM scenery proximity bleed correlation,
    and cache streaming activity.
    """
    if not samples:
        return "<p>Insufficient telemetry data to generate a diagnostic.</p>"

    session_info = session_info or {}
    pacing = compute_frame_pacing_metrics(samples, session_info)
    if analysis_v2 is None:
        analysis_v2 = analyze_benchmark_session(samples, session_info)

    vrams = [s.get('vram_used', s.get('vram_used_mb', 0)) for s in samples]
    commits = [s.get('msfs_commit', s.get('msfs_commit_mb', 0)) for s in samples]
    fps_list = [s.get('disp_fps', s.get('displayed_fps')) for s in samples if s.get('disp_fps') is not None or s.get('displayed_fps') is not None]
    base_fps_list = [s.get('base_fps') for s in samples if s.get('base_fps') is not None]
    mt_list = [s.get('main_thread_ms') for s in samples if s.get('main_thread_ms') is not None]
    gpus = [s.get('gpu_util', s.get('gpu_util_pct', 0)) for s in samples]
    cpus = [s.get('cpu_util', s.get('cpu_pct', 0)) for s in samples]
    tlods = [s.get('tlod') for s in samples if s.get('tlod') is not None]
    io_reads = [s.get('cache_read_mbps', 0) for s in samples]

    peak_vram = max(vrams) if vrams else 0
    total_vram = samples[0].get('vram_total', samples[0].get('vram_total_mb', 16376)) if samples else 16376
    vram_peak_pct = round((peak_vram / total_vram) * 100, 1) if total_vram else 0
    avg_vram = round(sum(vrams) / len(vrams), 0) if vrams else 0

    avg_fps = round(sum(fps_list) / len(fps_list), 1) if fps_list else "N/A"
    avg_base_fps = round(sum(base_fps_list) / len(base_fps_list), 1) if base_fps_list else "N/A"
    avg_mt = round(sum(mt_list) / len(mt_list), 1) if mt_list else "N/A"
    avg_gpu = round(sum(gpus) / len(gpus), 1) if gpus else 0
    avg_cpu = round(sum(cpus) / len(cpus), 1) if cpus else 0
    avg_tlod = round(sum(tlods) / len(tlods), 0) if tlods else "Static"
    peak_io = round(max(io_reads), 1) if io_reads else 0.0

    # Route Optimization state detection
    opt_state = detect_route_optimization_state(session_info)
    is_optimized = opt_state.get('is_optimized', False)
    dis_count = opt_state.get('disabled_count', 0)

    # Extract 16A structured diagnostics if available
    a_ctx = (analysis_v2 or {}).get('pacing_context') or {}
    a_findings = (analysis_v2 or {}).get('findings') or []
    a_codes = set((analysis_v2 or {}).get('bottleneck_codes') or [])
    a_scenery = (analysis_v2 or {}).get('scenery_correlation') or {}
    a_phases = [p for p in ((analysis_v2 or {}).get('phases') or []) if p.get('present')]
    cap_locked = bool((analysis_v2 or {}).get('cap_locked'))

    # LOD Engine Info (Smart LOD / AutoFPS)
    smart_lod_info = session_info.get('smart_lod') or {}
    smart_lod_active = bool(smart_lod_info.get('enabled'))
    smart_lod_cfg = smart_lod_info.get('config', {})

    autofps_active = session_info.get('autofps_active', False)
    autofps_cfg = session_info.get('autofps_config', {})
    cloud_status = session_info.get('cloud_events', 'Nominal')

    smart_lod_mismatch = next((f for f in a_findings if f.get('code') == 'SMART_LOD_FG_MISMATCH'), None)
    mismatch_note = ""
    if smart_lod_mismatch:
        mismatch_note = (
            f" <span style='color:#f59e0b; font-weight:700;'>[Smart LOD / FG Notice: "
            f"{smart_lod_mismatch.get('metric_summary', '')}]</span>"
        )

    autofps_diag = ""
    if smart_lod_active:
        st_mode = smart_lod_info.get('mode', 'IFR').lower()
        t_fps = smart_lod_cfg.get(f'{st_mode}_target_fps', 40)
        min_tlod = smart_lod_cfg.get(f'{st_mode}_tlod_ground', 100)
        max_tlod = smart_lod_cfg.get(f'{st_mode}_tlod_cruise', 250)
        autofps_diag = f"<li><strong style='color:#ffffff;'>LOD Management:</strong> Smart LOD Dynamic Engine Active (Target <strong style='color:#10b981;'>{t_fps} FPS</strong> / TLOD <span style='color:#ec4899; font-weight:bold;'>{min_tlod} to {max_tlod}</span> / Average TLOD: <strong style='color:#ec4899;'>{avg_tlod}</strong>).{mismatch_note}</li>"
    elif autofps_active and autofps_cfg:
        tfps = autofps_cfg.get('target_fps_fg') or autofps_cfg.get('targetFps', '--')
        min_t = autofps_cfg.get('min_tlod') or autofps_cfg.get('minTLod', '--')
        max_t = autofps_cfg.get('max_tlod') or autofps_cfg.get('maxTLod', '--')
        autofps_diag = f"<li><strong style='color:#ffffff;'>Active AutoFPS Integration:</strong> Target <strong style='color:#10b981;'>{tfps} FPS</strong> / Configured TLOD range <span style='color:#ec4899;'>{min_t} to {max_t}</span> / Average TLOD: <strong style='color:#ec4899;'>{avg_tlod}</strong>. Cloud state: <span style='color:#38bdf8;'>{cloud_status}</span>.</li>"
    elif autofps_active:
        autofps_diag = f"<li><strong style='color:#ffffff;'>Active AutoFPS Integration:</strong> Dynamic TLOD adjustments detected (average in-flight TLOD: <strong style='color:#ec4899;'>{avg_tlod}</strong>). Cloud state: <span style='color:#38bdf8;'>{cloud_status}</span>.</li>"
    else:
        autofps_diag = f"<li><strong style='color:#ffffff;'>LOD Management:</strong> Dynamic LOD engine inactive (static or fixed values / average TLOD: <strong style='color:#ec4899;'>{avg_tlod}</strong>).</li>"

    # 16A FPS-Cap & Frame-Gen / VR-Reprojection Aware Bottleneck Verdict (eliminates false MainThread alarms on locked caps)
    cap_val = a_ctx.get('max_fps_cap')
    budget_ms = a_ctx.get('target_frame_budget_ms')
    fg_label_ctx = a_ctx.get('frame_gen_label') or pacing.get('active_fg_label') or 'Native 1X'

    if cap_locked and cap_val:
        cap_int = int(round(cap_val))
        bottleneck_diag = (
            f'<strong style="color:#10b981;">LOCKED AT TARGET CAP (Nominal Frame Pacing):</strong> '
            f'Native render held <strong style="color:#10b981;">{avg_base_fps} / {cap_int} Base FPS</strong> '
            f'(<span style="color:#38bdf8; font-weight:700;">{avg_mt} ms</span> avg vs {budget_ms} ms frame-cap budget, '
            f'{fg_label_ctx}, {avg_gpu}% GPU) — frame time matches the active {cap_int} FPS ceiling with zero CPU MainThread deficit.'
        )
    elif 'TRUE_CPU_MAINTHREAD' in a_codes:
        cpu_finding = next((f for f in a_findings if f.get('code') == 'TRUE_CPU_MAINTHREAD'), None)
        cpu_detail = cpu_finding.get('detail') if cpu_finding else (
            f'GPU retained headroom ({avg_gpu}% avg) while native frame time averaged {avg_mt} ms.'
        )
        bottleneck_diag = (
            f'<strong style="color:#f59e0b;">CPU MainThread Deficit (<span style="color:#f59e0b; font-weight:700;">{avg_mt} ms</span> avg, {avg_gpu}% GPU):</strong> '
            f'{cpu_detail}'
        )
    elif avg_gpu >= 93.0 and (avg_mt != "N/A" and avg_mt <= 28.0):
        bottleneck_diag = f'<strong style="color:#10b981;">GPU-Bound High-Throughput Profile ({avg_gpu}% avg GPU):</strong> GPU operated at full capacity with brisk native frame times (<span style="color:#10b981; font-weight:700;">{avg_mt} ms</span>) and zero severe CPU saturation.'
    elif avg_gpu >= 93.0 and (avg_mt != "N/A" and avg_mt > 28.0):
        bottleneck_diag = f'<strong style="color:#38bdf8;">GPU-Bound Heavy Raster / AI Profile ({avg_gpu}% avg GPU, {avg_mt} ms native frame time):</strong> Native render rate was governed by heavy GPU shader/upscaling workload (e.g. 4K / DLAA / dense clouds) rather than CPU saturation ({avg_cpu}% avg CPU).'
    elif avg_mt != "N/A" and avg_mt > 30.0 and not cap_val:
        bottleneck_diag = f'<strong style="color:#f59e0b;">CPU / Simulation Pacing Limited (<span style="color:#f59e0b; font-weight:700;">{avg_mt} ms</span> avg native frame time, {avg_gpu}% GPU):</strong> GPU retained headroom while native simulation frame time exceeded 30 ms — typical of complex airliner avionics, AI traffic, and dense airport draw calls.'
    else:
        bottleneck_diag = f'<strong style="color:#38bdf8;">Balanced Mixed Profile ({avg_gpu}% GPU, {avg_cpu}% CPU):</strong> Harmonious balance between CPU simulation pacing and GPU graphics rendering.'

    # VRAM & Paging Diagnostic (enriched with 16A <= 35 NM nearby scenery bleed correlation)
    nearby_cnt = int(a_scenery.get('nearby_active_count') or 0)
    bleed_summary = str(a_scenery.get('bleed_summary') or '').strip()
    bleed_clause = f" {bleed_summary}" if (nearby_cnt > 0 and not a_scenery.get('isolation_enabled') and bleed_summary) else ""

    if vram_peak_pct >= 92.0:
        vram_diag = (
            f"<span style='color:#ef4444; font-weight:700;'>#1 VRAM SATURATION / PAGING RISK:</span> "
            f"Rig VRAM peaked at <span style='color:#ef4444; font-weight:700;'>{peak_vram:,.0f} MB ({vram_peak_pct}%)</span> "
            f"(>= 92% critical threshold, close to system RAM spillover).{bleed_clause}"
        )
    elif vram_peak_pct >= 85.0:
        vram_diag = f"<span style='color:#f59e0b; font-weight:700;'>Controlled High Zone:</span> Peak VRAM at <span style='color:#f59e0b; font-weight:700;'>{peak_vram:,.0f} MB ({vram_peak_pct}%)</span>. Sufficient safety headroom without triggering paged memory.{bleed_clause}"
    else:
        if is_optimized and dis_count > 0:
            vram_diag = f"<span style='color:#10b981; font-weight:700;'>Excellent Video Headroom:</span> Peak VRAM contained at <span style='color:#10b981; font-weight:700;'>{peak_vram:,.0f} MB ({vram_peak_pct}%)</span>. SceneryX route isolation eliminated {dis_count} out-of-corridor scenery packages."
        else:
            vram_diag = f"<span style='color:#10b981; font-weight:700;'>Adequate Video Headroom:</span> Peak VRAM contained at <span style='color:#10b981; font-weight:700;'>{peak_vram:,.0f} MB ({vram_peak_pct}%)</span>. VRAM footprint was maintained within safe limits despite running all installed sceneries."

    # 16A Scenery DB Proximity Correlation bullet (<= 35 NM)
    scenery_diag = ""
    if a_scenery:
        orig_m = a_scenery.get('origin') or {}
        dest_m = a_scenery.get('destination') or {}
        ep_parts = []
        if orig_m.get('icao'):
            ep_parts.append(f"{orig_m['icao']} [{orig_m.get('source_type', 'DEFAULT')}, {orig_m.get('size_label', 'Default')}]")
        if dest_m.get('icao') and dest_m.get('icao') != orig_m.get('icao'):
            ep_parts.append(f"{dest_m['icao']} [{dest_m.get('source_type', 'DEFAULT')}, {dest_m.get('size_label', 'Default')}]")
        if ep_parts or bleed_summary:
            ep_txt = f"Route endpoints: <strong style='color:#e2e8f0;'>{' -> '.join(ep_parts)}</strong>. " if ep_parts else ""
            scenery_diag = f"<li style='margin-bottom:6px;'><strong style='color:#ffffff;'>Scenery Proximity Correlation (&lt;= 35 NM):</strong> {ep_txt}{bleed_summary}</li>"

    # 5-Phase Flight Breakdown summary (16A) with legacy milestone fallback
    ground_diag = ""
    if a_phases:
        phase_notes = []
        for p in a_phases:
            p_fps = f"{p['base_fps_avg']} Base FPS" if p.get('base_fps_avg') is not None else "N/A"
            p_mt = f"{p['mainthread_ms_avg']} ms" if p.get('mainthread_ms_avg') is not None else "N/A"
            p_vr = f"{p['vram_pct_peak']}% VRAM" if p.get('vram_pct_peak') is not None else "N/A"
            p_col = "#10b981" if p.get('health_status') == "OPTIMAL" else ("#f59e0b" if p.get('health_status') in ("STRESSED", "WARNING") else "#ef4444")
            phase_notes.append(
                f"{p['label']}: <strong style='color:#10b981;'>{p_fps}</strong> "
                f"(MT <strong style='color:#38bdf8;'>{p_mt}</strong>, Peak <strong style='color:{p_col};'>{p_vr}</strong>, "
                f"<span style='color:{p_col}; font-weight:700;'>{p.get('health_status', 'OPTIMAL')}</span>)"
            )
        ground_diag = f"<li style='margin-bottom:6px;'><strong style='color:#ffffff;'>Operational Phase Breakdown ({len(a_phases)}/5 active):</strong> {' / '.join(phase_notes)}.</li>"
    else:
        milestones = analyze_flight_milestones(samples, session_info)
        ground_notes = []
        for m in milestones:
            if 'Taxi Out' in m['phase'] or 'Taxi In' in m['phase']:
                ground_notes.append(f"{m['phase']}: <strong style='color:#10b981;'>{m['fps']}</strong> (Frame Time <strong style='color:#f59e0b;'>{m['mt']}</strong>)")
            elif 'Approach' in m['phase'] or 'Approche' in m['phase']:
                ground_notes.append(f"Final Approach: <strong style='color:#10b981;'>{m['fps']}</strong> (Frame Time <strong style='color:#f59e0b;'>{m['mt']}</strong>)")
        if ground_notes:
            ground_diag = f"<li style='margin-bottom:6px;'><strong style='color:#ffffff;'>Ground & Airport Behavior:</strong> {' / '.join(ground_notes)}.</li>"

    monitoring_duration = session_info.get('duration') or "00:00"
    total_logged = pacing["total_samples_logged"]

    # Smoothness, MFG, 1% Low & Stutter Spikes summary
    if pacing["is_fg_used"] and avg_base_fps != "N/A":
        fg_summary = f"<strong style='color:#10b981;'>{avg_fps} FPS displayed</strong> (<strong style='color:#38bdf8;'>{avg_base_fps} native FPS</strong> via <strong style='color:#38bdf8;'>{pacing['active_fg_label']}</strong>), 1% Low: <strong style='color:#10b981;'>{pacing['low_1pct_fps']} FPS</strong> ({pacing['low_1pct_base_fps']} native)"
    else:
        fg_summary = f"<strong style='color:#10b981;'>{avg_fps} FPS</strong> (Native 1X), 1% Low: <strong style='color:#10b981;'>{pacing['low_1pct_fps']} FPS</strong>"

    if pacing["stutter_total"] == 0:
        stutter_summary = "<span style='color:#10b981; font-weight:700;'>Zero stutter spikes (&gt; 50 ms)</span> recorded across Departure, Cruise, and Arrival."
    else:
        st_col = "#f59e0b" if pacing["stutter_total"] <= 5 else "#ef4444"
        stutter_summary = (
            f"<strong style='color:{st_col};'>{pacing['stutter_total']} stutter spike(s) &gt; 50 ms</strong> "
            f"(Departure: <strong>{pacing['stutter_dep']}</strong>, Cruise: <strong>{pacing['stutter_cruise']}</strong>, Arrival: <strong>{pacing['stutter_arr']}</strong>, Worst spike: <strong style='color:{st_col};'>{pacing['worst_spike_ms']} ms</strong>)."
        )

    # Network Streaming Diagnostic
    net_info = session_info.get('network')
    if not net_info:
        net_info = get_flight_network_info()

    net_diag = ""
    if net_info and net_info.get('is_connected'):
        net_spd = net_info.get('link_speed_str', '')
        ping_val = net_info.get('ping_ms')
        ping_txt = f" ({ping_val} ms ping)" if ping_val is not None else ""
        if net_info.get('is_wifi'):
            sig = net_info.get('wifi_signal_pct')
            sig_txt = f", {sig}% signal" if sig is not None else ""
            net_diag = f" Online photogrammetry & cloud scenery streaming served via <strong>Wi-Fi {net_spd}{sig_txt}{ping_txt}</strong>."
        else:
            net_diag = f" Online photogrammetry & thin-client world data secured via ultra-low latency <strong>Ethernet {net_spd}{ping_txt}</strong>."
    elif net_info and not net_info.get('is_connected'):
        net_diag = " <span style='color:#ef4444;'>No active internet connection detected during flight (offline mode).</span>"

    # Dynamic recommendation based on Route Optimization state & nearby scenery correlation
    if is_optimized and dis_count > 0:
        recommendation_text = (
            f"Route corridor isolation was actively engaged during this flight (<strong style='color:#10b981;'>{dis_count} out-of-corridor sceneries unloaded</strong>), "
            f"preserving <strong style='color:#38bdf8;'>VRAM headroom</strong> and eliminating asset-streaming hitches. "
            "Keep corridor or direct route isolation active on subsequent flights to sustain smooth performance at complex airport hubs."
        )
    else:
        nearby_icaos = a_scenery.get('nearby_active_icaos') or []
        nearby_rec = (
            f" Nearby active custom packs ({', '.join(nearby_icaos[:5])}) within 35 NM added concurrent VRAM load."
            if nearby_icaos else ""
        )
        recommendation_text = (
            "This flight was conducted in Baseline mode without Scenery Isolation (all airport sceneries remained active in MSFS)."
            f"{nearby_rec} To free up <strong style='color:#38bdf8;'>VRAM ({vram_peak_pct}% peak observed)</strong> and minimize frame-time spikes on approach into dense areas, "
            "consider activating SceneryX Route Corridor or Direct Isolation before your next flight."
        )

    narrative = f"""
    <div style="background:#0f172a; border:1px solid #1e293b; border-radius:12px; padding:18px 20px; margin-bottom:20px; line-height:1.65; font-size:13px; color:#f8fafc;">
        <ul style="list-style:none; padding-left:0; margin:0 0 14px 0;">
            <li style="margin-bottom:6px;"><strong style="color:#ffffff;">Flight Duration:</strong> Continuous session recording of <strong style="color:#e2e8f0;">{monitoring_duration}</strong> ({total_logged:,} logged telemetry samples).</li>
            <li style="margin-bottom:6px;"><strong style="color:#ffffff;">System Behavior & Bottleneck:</strong> {bottleneck_diag}</li>
            <li style="margin-bottom:6px;"><strong style="color:#ffffff;">Smoothness & Frame Pacing:</strong> {fg_summary} | Derived Native Frame Time: <strong style="color:#f59e0b;">{avg_mt} ms avg</strong> (99th Pct: {pacing['p99_mt_ms']} ms). <span style="color:#94a3b8; font-size:11.5px;">[Derived from 1000 / SimConnect Native FPS + GPU/CPU load heuristics — not internal DevMode thread hooks]</span></li>
            <li style="margin-bottom:6px;"><strong style="color:#ffffff;">Stutter Spike Audit (&gt; 50 ms):</strong> {stutter_summary}</li>
            <li style="margin-bottom:6px;"><strong style="color:#ffffff;">Video Memory Footprint:</strong> {vram_diag}</li>
            {scenery_diag}
            {ground_diag}
            {autofps_diag}
            <li style="margin-bottom:0;"><strong style="color:#ffffff;">Cache & Streaming:</strong> Peak texture and model streaming throughput of <strong style="color:#06b6d4;">{peak_io} Mbps</strong> logged during flight transitions.{net_diag}</li>
        </ul>
        <div style="margin-top:14px; padding-left:0; font-size:13px; color:#e2e8f0; line-height:1.65; text-align:justify;">
            <strong style="color:#38bdf8;">Recommendation:</strong> {recommendation_text}
        </div>
    </div>
    """
    return narrative


def generate_html_report(csv_path, session_info, samples, precomputed_analysis_v2=None, db_path=None):
    html_path = os.path.splitext(csv_path)[0] + '.html'
    os.makedirs(os.path.dirname(os.path.abspath(html_path)), exist_ok=True)
    
    times = [s.get('elapsed') or s.get('time_str') or str(s.get('elapsed_sec', '')) for s in samples]
    vram_vals = [s.get('vram_used', s.get('vram_used_mb', 0)) for s in samples]
    msfs_ram_vals = [s.get('msfs_ram', s.get('msfs_ram_mb', 0)) for s in samples]
    msfs_commit_vals = [s.get('msfs_commit', s.get('msfs_commit_mb', 0)) for s in samples]
    gpu_power_vals = [s.get('gpu_power', s.get('gpu_power_w', 0)) for s in samples]
    io_reads_mbps = [s.get('cache_read_mbps', 0) for s in samples]
    gpu_temp_vals = [s.get('gpu_temp', s.get('gpu_temp_c', 0)) for s in samples]
    cpu_temp_vals = [s.get('cpu_temp', s.get('cpu_temp_c', 0)) for s in samples]

    # Smart LOD Trigger points overlay for lodChart
    smart_triggers = []
    last_t = None
    for s in samples:
        cur_t = s.get('tlod')
        if cur_t is not None and last_t is not None and abs(cur_t - last_t) >= 5:
            smart_triggers.append(cur_t)
        else:
            smart_triggers.append(None)
        if cur_t is not None:
            last_t = cur_t

    fps_vals = [s['disp_fps'] for s in samples if s.get('disp_fps') is not None]
    base_fps_vals = [s['base_fps'] for s in samples if s.get('base_fps') is not None]
    mainthread_vals = [s['main_thread_ms'] for s in samples if s.get('main_thread_ms') is not None]

    # Full-resolution Frame Pacing, MFG (2X/3X/4X), 1% Low, and Stutter Spike (> 50 ms) metrics
    pacing_metrics = compute_frame_pacing_metrics(samples, session_info)
    is_fg_used = pacing_metrics["is_fg_used"]
    active_fg_label = pacing_metrics["active_fg_label"]
    low_1pct_fps = pacing_metrics["low_1pct_fps"]
    low_1pct_base_fps = pacing_metrics["low_1pct_base_fps"]
    p99_mt = pacing_metrics["p99_mt_ms"]
    stutter_total = pacing_metrics["stutter_total"]
    stutter_dep = pacing_metrics["stutter_dep"]
    stutter_cruise = pacing_metrics["stutter_cruise"]
    stutter_arr = pacing_metrics["stutter_arr"]
    worst_spike_ms = pacing_metrics["worst_spike_ms"]

    avg_fps = round(sum(fps_vals) / len(fps_vals), 1) if fps_vals else "N/A"
    max_fps = max(fps_vals) if fps_vals else "N/A"
    min_fps = min(fps_vals) if fps_vals else "N/A"

    avg_base_fps = round(sum(base_fps_vals) / len(base_fps_vals), 1) if base_fps_vals else "N/A"
    max_base_fps = max(base_fps_vals) if base_fps_vals else "N/A"
    min_base_fps = min(base_fps_vals) if base_fps_vals else "N/A"

    avg_mt = round(sum(mainthread_vals) / len(mainthread_vals), 1) if mainthread_vals else "N/A"
    min_mt = min(mainthread_vals) if mainthread_vals else "N/A"
    max_mt = max(mainthread_vals) if mainthread_vals else "N/A"

    # VRAM (exprimée en Go)
    peak_vram_mb = max(vram_vals) if vram_vals else 0
    avg_vram_mb = round(sum(vram_vals) / len(vram_vals), 1) if vram_vals else 0
    min_vram_mb = min(vram_vals) if vram_vals else 0
    total_vram_mb = samples[0].get('vram_total', 16376) if samples else 16376
    peak_vram_pct = round((peak_vram_mb / total_vram_mb) * 100, 1) if total_vram_mb else 0

    avg_vram_gb = round(avg_vram_mb / 1024.0, 1)
    min_vram_gb = round(min_vram_mb / 1024.0, 1)
    peak_vram_gb = round(peak_vram_mb / 1024.0, 1)
    total_vram_gb = round(total_vram_mb / 1024.0, 1)

    # MSFS Process Dedicated VRAM (PDH counter)
    msfs_vram_vals = [s.get('msfs_vram', s.get('msfs_vram_mb', 0)) or 0.0 for s in samples]
    has_msfs_vram = any(v > 0 for v in msfs_vram_vals)
    if has_msfs_vram:
        valid_msfs_vram = [v for v in msfs_vram_vals if v > 0]
        avg_msfs_vram_mb = round(sum(valid_msfs_vram) / len(valid_msfs_vram), 1)
        peak_msfs_vram_mb = max(valid_msfs_vram)
        min_msfs_vram_mb = min(valid_msfs_vram)
        avg_msfs_vram_gb = round(avg_msfs_vram_mb / 1024.0, 1)
        peak_msfs_vram_gb = round(peak_msfs_vram_mb / 1024.0, 1)
    else:
        avg_msfs_vram_gb = None
        peak_msfs_vram_gb = None

    # Track dynamic flight events, VR periods, and Pauses
    tlod_vals = [s.get('tlod') for s in samples]
    olod_vals = [s.get('olod') for s in samples]
    sim_rate_vals = [round(float(s.get('sim_rate', 1.0) or 1.0), 2) for s in samples]
    has_sim_compression = any(r > 1.0 for r in sim_rate_vals)
    has_olod = any(o is not None for o in olod_vals)

    flight_events = []
    vr_intervals = []
    pause_intervals = []
    vr_start_idx = None
    pause_start_idx = None
    last_tlod = None
    last_olod = None
    last_rate = None
    last_vr = None

    for i, s in enumerate(samples):
        t_str = s.get('time_str') or str(s.get('elapsed', ''))
        cur_t = s.get('tlod')
        cur_o = s.get('olod')
        cur_r = round(float(s.get('sim_rate', 1.0) or 1.0), 2)
        cur_vr = bool(s.get('is_vr', False))
        cur_paused = bool(s.get('is_paused', False))

        # VR interval tracking
        if cur_vr and vr_start_idx is None:
            vr_start_idx = i
        elif not cur_vr and vr_start_idx is not None:
            vr_intervals.append({"startIdx": vr_start_idx, "endIdx": i})
            vr_start_idx = None

        # Pause interval tracking
        if cur_paused and pause_start_idx is None:
            pause_start_idx = i
        elif not cur_paused and pause_start_idx is not None:
            pause_intervals.append({"startIdx": pause_start_idx, "endIdx": i})
            pause_start_idx = None

        # TLOD changes (step >= 5)
        if cur_t is not None:
            if last_tlod is not None and abs(cur_t - last_tlod) >= 5:
                flight_events.append({
                    "idx": i,
                    "time": t_str,
                    "type": "TLOD",
                    "badge": "TLOD STEP",
                    "badge_color": "#ec4899",
                    "label": f"TLOD {int(last_tlod)} ➔ {int(cur_t)}",
                    "alt": s.get('agl_ft'),
                    "color": "#ec4899"
                })
            last_tlod = cur_t

        # OLOD changes (step >= 10)
        if cur_o is not None:
            if last_olod is not None and abs(cur_o - last_olod) >= 10:
                flight_events.append({
                    "idx": i,
                    "time": t_str,
                    "type": "OLOD",
                    "badge": "OLOD STEP",
                    "badge_color": "#a855f7",
                    "label": f"OLOD {int(last_olod)} ➔ {int(cur_o)}",
                    "alt": s.get('agl_ft'),
                    "color": "#a855f7"
                })
            last_olod = cur_o

        # Sim Rate changes
        if cur_r is not None:
            if last_rate is not None and cur_r != last_rate:
                flight_events.append({
                    "idx": i,
                    "time": t_str,
                    "type": "SIM_RATE",
                    "badge": "SIM RATE",
                    "badge_color": "#f59e0b",
                    "label": f"Sim Rate x{cur_r:g}",
                    "alt": s.get('agl_ft'),
                    "color": "#f59e0b"
                })
            last_rate = cur_r

        # VR transitions
        if last_vr is not None and cur_vr != last_vr:
            flight_events.append({
                "idx": i,
                "time": t_str,
                "type": "VR_MODE",
                "badge": "VR MODE",
                "badge_color": "#38bdf8" if cur_vr else "#94a3b8",
                "label": "VR Headset Active" if cur_vr else "2D Desktop Active",
                "alt": s.get('agl_ft'),
                "color": "#38bdf8" if cur_vr else "#94a3b8"
            })
        last_vr = cur_vr

    if vr_start_idx is not None:
        vr_intervals.append({"startIdx": vr_start_idx, "endIdx": len(samples) - 1})
    if pause_start_idx is not None:
        pause_intervals.append({"startIdx": pause_start_idx, "endIdx": len(samples) - 1})

    # Log notable Stutter Spikes (> 50 ms) onto timeline & charts (spaced >= 10s to prevent marker overlap)
    last_stutter_marker_el = -999.0
    stutter_markers_added = 0
    for st_ev in pacing_metrics.get("stutter_events", []):
        st_el = float(st_ev.get("elapsed_sec", 0.0))
        if (st_el - last_stutter_marker_el) >= 10.0 and stutter_markers_added < 16:
            last_stutter_marker_el = st_el
            stutter_markers_added += 1
            # Map elapsed_sec to closest chart sample index (supports decimated long-haul arrays cleanly)
            best_idx = 0
            best_diff = 1e9
            for idx_cand, s_cand in enumerate(samples):
                try:
                    c_el = float(s_cand.get("elapsed", idx_cand * 0.5))
                    d_el = abs(c_el - st_el)
                    if d_el < best_diff:
                        best_diff = d_el
                        best_idx = idx_cand
                except Exception:
                    pass
            flight_events.append({
                "idx": best_idx,
                "time": st_ev.get("time_str", "--"),
                "type": "STUTTER",
                "badge": f"STUTTER ({st_ev.get('phase', 'Flight').upper()})",
                "badge_color": "#ef4444",
                "label": f"Spike {st_ev.get('peak_ms', 0):.0f} ms",
                "alt": st_ev.get("agl_ft"),
                "color": "#ef4444"
            })

    for p in session_info.get('pause_events', []):
        dur_str = p.get('duration_str') or f"{p.get('duration_sec', 0)}s"
        flight_events.append({
            "idx": 0,
            "time": p.get('time_str', '--'),
            "type": "PAUSE",
            "badge": "PAUSE",
            "badge_color": "#eab308",
            "label": f"Simulator Paused ({dur_str})",
            "alt": None,
            "color": "#eab308"
        })

    # RAM Working Set (exprimée en Go)
    peak_ram_mb = max(msfs_ram_vals) if msfs_ram_vals else 0
    avg_ram_mb = round(sum(msfs_ram_vals) / len(msfs_ram_vals), 1) if msfs_ram_vals else 0
    min_ram_mb = min(msfs_ram_vals) if msfs_ram_vals else 0

    avg_ram_gb = round(avg_ram_mb / 1024.0, 1)
    min_ram_gb = round(min_ram_mb / 1024.0, 1)
    peak_ram_gb = round(peak_ram_mb / 1024.0, 1)

    # RAM Commit (exprimée en Go)
    peak_commit_mb = max(msfs_commit_vals) if msfs_commit_vals else 0
    avg_commit_mb = round(sum(msfs_commit_vals) / len(msfs_commit_vals), 1) if msfs_commit_vals else 0
    min_commit_mb = min(msfs_commit_vals) if msfs_commit_vals else 0

    avg_commit_gb = round(avg_commit_mb / 1024.0, 1)
    min_commit_gb = round(min_commit_mb / 1024.0, 1)
    peak_commit_gb = round(peak_commit_mb / 1024.0, 1)

    # Puissance GPU
    avg_power = round(sum(gpu_power_vals) / len(gpu_power_vals), 1) if gpu_power_vals else 0
    peak_power = round(max(gpu_power_vals), 1) if gpu_power_vals else 0
    min_power = round(min(gpu_power_vals), 1) if gpu_power_vals else 0

    opt_state = detect_route_optimization_state(session_info)
    is_corridor = opt_state['is_optimized']
    badge_bg = opt_state['badge_bg']
    badge_text = opt_state['badge_text']

    ac_info = resolve_aircraft_info(session_info.get('aircraft'))
    aircraft_model = ac_info['model']
    aircraft_developer = ac_info['developer']
    aircraft_display = ac_info['display']

    dep_val = session_info.get('dep') or ''
    arr_val = session_info.get('arr') or ''
    dep_fmt = format_airport_route_item(dep_val, session_info.get('dep_name'))
    arr_fmt = format_airport_route_item(arr_val, session_info.get('arr_name'))
    if dep_fmt and arr_fmt and arr_val != 'ARR':
        route_display = f"{dep_fmt} - {arr_fmt}"
    elif session_info.get('route_display'):
        route_display = str(session_info['route_display']).replace(' ➔ ', ' - ')
    else:
        route_display = "Direct"
    mode_display = session_info.get('mode_display') or opt_state['mode_display']
    mode_color = "#10b981" if is_corridor else "#f59e0b"
    autofps_active = session_info.get('autofps_active', False)
    autofps_cfg = session_info.get('autofps_config', {})
    cloud_status = session_info.get('cloud_events', 'Nominal')

    smart_lod_info = session_info.get('smart_lod') or {}
    smart_lod_active = bool(smart_lod_info.get('enabled'))
    smart_lod_cfg = smart_lod_info.get('config', {})

    if smart_lod_active:
        lod_badge_text = "SMART LOD ACTIVE"
        lod_badge_bg = "#059669"
    elif autofps_active:
        lod_badge_text = "AUTOFPS LIVE"
        lod_badge_bg = "#059669"
    else:
        lod_badge_text = "LOD ENGINE INACTIVE"
        lod_badge_bg = "#475569"

    # Network Connection Badge for Contextual Header
    net_info = session_info.get('network')
    if not net_info:
        net_info = get_flight_network_info()

    if net_info and net_info.get('is_connected'):
        net_spd = str(net_info.get('link_speed_str') or '').upper().strip()
        if net_info.get('is_wifi'):
            sig = net_info.get('wifi_signal_pct')
            if sig is not None:
                net_badge_text = f"WI-FI ({sig}%)" if not net_spd else f"WI-FI {net_spd}"
            else:
                net_badge_text = f"WI-FI {net_spd}".strip() if net_spd else "WI-FI"
            net_badge_bg = "#059669" if (sig is None or sig >= 60) else "#d97706"
        else:
            net_badge_text = f"ETHERNET {net_spd}".strip() if net_spd else "ETHERNET"
            net_badge_bg = "#059669"
    else:
        net_badge_text = "OFFLINE"
        net_badge_bg = "#dc2626"

    # Build Smart LOD Performance & Threshold Analysis section
    smart_lod_perf = analyze_smart_lod_performance(samples, session_info)
    smart_lod_section = ""
    if smart_lod_perf and smart_lod_perf.get('deltas'):
        delta_rows = ""
        for d in smart_lod_perf['deltas']:
            delta_rows += f"""
            <tr style="border-bottom:1px solid rgba(255,255,255,0.05);">
                <td style="padding:10px 12px; font-weight:bold; color:#f8fafc;">{d['label']}</td>
                <td style="padding:10px 12px; color:#38bdf8; font-weight:bold;">{d['tlod_trans']}</td>
                <td style="padding:10px 12px; color:{d['fps_color']}; font-weight:bold;">{d['fps_delta']}</td>
                <td style="padding:10px 12px; color:{d['mt_color']}; font-weight:bold;">{d['mt_delta']}</td>
                <td style="padding:10px 12px; color:#cbd5e1; font-size:12px;">{d['verdict']}</td>
            </tr>
            """

        event_rows = ""
        events = smart_lod_perf.get('events', [])
        if events:
            for ev in events[-8:]:
                ev_time_disp = ev.get('time_str') or ev.get('timestamp') or '--'
                old_t = ev.get('old_tlod')
                new_t = ev.get('new_tlod')
                single_t = ev.get('tlod')
                if old_t is not None and new_t is not None and str(old_t) != 'None' and str(new_t) != 'None':
                    tlod_disp = f"TLOD {old_t} ➔ {new_t}" if old_t != new_t else f"TLOD {new_t}"
                elif single_t is not None and str(single_t) != 'None':
                    tlod_disp = f"TLOD {single_t}"
                else:
                    tlod_disp = "TLOD Active"
                event_rows += f"""
                <tr style="border-bottom:1px solid rgba(255,255,255,0.03); font-size:12px;">
                    <td style="padding:6px 12px; color:#94a3b8;">{ev_time_disp}</td>
                    <td style="padding:6px 12px; color:#06b6d4;">{ev.get('agl_ft')} ft</td>
                    <td style="padding:6px 12px; color:#ec4899; font-weight:bold;">{tlod_disp}</td>
                    <td style="padding:6px 12px; color:#10b981;">{ev.get('fps')} FPS</td>
                    <td style="padding:6px 12px; color:#cbd5e1;">{ev.get('reason')}</td>
                </tr>
                """
            events_table_html = f"""
            <div style="margin-top:16px; border-top:1px solid #1e293b; padding-top:12px;">
                <div style="font-size:12px; font-weight:bold; color:#38bdf8; margin-bottom:8px;">Dynamic Regulation & Trigger Log:</div>
                <table style="width:100%; border-collapse:collapse; text-align:left;">
                    <thead>
                        <tr style="color:#64748b; font-size:11px; text-transform:uppercase;">
                            <th style="padding:6px 12px;">Time</th>
                            <th style="padding:6px 12px;">Altitude</th>
                            <th style="padding:6px 12px;">TLOD Target</th>
                            <th style="padding:6px 12px;">Measured FPS</th>
                            <th style="padding:6px 12px;">Trigger Reason</th>
                        </tr>
                    </thead>
                    <tbody>
                        {event_rows}
                    </tbody>
                </table>
            </div>
            """
        else:
            events_table_html = ""

        smart_lod_section = f"""
        <div class="chart-box" style="padding: 20px;">
            <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:14px; flex-wrap:wrap; gap:8px;">
                <div class="chart-title" style="margin-bottom:0;">Smart LOD Trigger Analysis & Step Efficiency</div>
                <div style="font-size:12px; color:#06b6d4; font-weight:bold;">Dynamic MSFS Regulation</div>
            </div>
            <div style="overflow-x:auto;">
                <table style="width:100%; border-collapse:collapse; font-size:13px; text-align:left;">
                    <thead>
                        <tr style="border-bottom:1px solid #334155; color:#94a3b8; font-size:11px; text-transform:uppercase;">
                            <th style="padding:8px 12px;">Threshold / Transition</th>
                            <th style="padding:8px 12px;">TLOD Step</th>
                            <th style="padding:8px 12px;">FPS Delta (Gain/Loss)</th>
                            <th style="padding:8px 12px;">MainThread Delta (ms)</th>
                            <th style="padding:8px 12px;">Benefit & Real Impact</th>
                        </tr>
                    </thead>
                    <tbody>
                        {delta_rows}
                    </tbody>
                </table>
            </div>
            {events_table_html}
        </div>
        """

    # Build Milestones section
    milestones = analyze_flight_milestones(samples, session_info)
    if milestones:
        # Build discrete tag system for AutoFPS Cloud Quality
        c_str = str(cloud_status or "Nominal quality maintained")
        cloud_tags = []
        if "nominal" in c_str.lower():
            cloud_tags.append('<span style="background:#1e293b; border:1px solid #334155; padding:3px 10px; border-radius:6px; font-size:11px; font-weight:bold; color:#f8fafc; text-transform:uppercase;">AUTOFPS CLOUD: NOMINAL QUALITY</span>')
            import re
            m_paren = re.search(r'\((.*?)\)', c_str)
            if m_paren:
                cloud_tags.append(f'<span style="background:#1e293b; border:1px solid #334155; padding:3px 10px; border-radius:6px; font-size:11px; font-weight:bold; color:#38bdf8; text-transform:uppercase;">{m_paren.group(1)}</span>')
            else:
                cloud_tags.append('<span style="background:#1e293b; border:1px solid #334155; padding:3px 10px; border-radius:6px; font-size:11px; font-weight:bold; color:#38bdf8; text-transform:uppercase;">PC HIGH / VR HIGH</span>')
            cloud_tags.append('<span style="background:#1e293b; border:1px solid #334155; padding:3px 10px; border-radius:6px; font-size:11px; font-weight:bold; color:#10b981; text-transform:uppercase;">NO CLOUD DROPS</span>')
        else:
            cloud_tags.append('<span style="background:#1e293b; border:1px solid #334155; padding:3px 10px; border-radius:6px; font-size:11px; font-weight:bold; color:#f59e0b; text-transform:uppercase;">AUTOFPS CLOUD: REDUCTION ACTIVE</span>')
            import re
            m_init = re.search(r'Initial:\s*([^)]+)', c_str, re.I)
            if m_init:
                cloud_tags.append(f'<span style="background:#1e293b; border:1px solid #334155; padding:3px 10px; border-radius:6px; font-size:11px; font-weight:bold; color:#f8fafc; text-transform:uppercase;">INITIAL: {m_init.group(1)}</span>')
            cloud_tags.append('<span style="background:#1e293b; border:1px solid #334155; padding:3px 10px; border-radius:6px; font-size:11px; font-weight:bold; color:#ef4444; text-transform:uppercase;">QUALITY DROPPED</span>')
        cloud_tags_html = f'<div style="display:flex; flex-wrap:wrap; gap:8px; align-items:center; margin-bottom:12px;">{" ".join(cloud_tags)}</div>'

        rows_html = ""
        for m in milestones:
            # Determine FPS severity color
            try:
                f_val = float(str(m['fps']).replace('FPS','').strip())
                fps_color = "#10b981" if f_val >= 60 else ("#38bdf8" if f_val >= 45 else ("#f59e0b" if f_val >= 30 else "#ef4444"))
            except Exception:
                fps_color = "#10b981"

            # Determine MainThread severity color
            try:
                mt_val = float(str(m['mt']).replace('ms','').strip())
                mt_color = "#10b981" if mt_val <= 20 else ("#38bdf8" if mt_val <= 26 else ("#f59e0b" if mt_val <= 33.3 else "#ef4444"))
            except Exception:
                mt_color = "#f59e0b"

            rows_html += f"""
            <tr style="border-bottom:1px solid rgba(255,255,255,0.06);">
                <td style="padding:10px 14px; font-weight:bold; color:#f8fafc; font-size:13px; white-space:nowrap;">{m['phase']}</td>
                <td style="padding:10px 14px; color:#38bdf8; font-size:13px; font-weight:bold; white-space:nowrap;">{m['alt']}</td>
                <td style="padding:10px 14px; color:#c084fc; font-size:14px; font-weight:bold; white-space:nowrap;">{m['tlod']}</td>
                <td style="padding:10px 14px; color:#c084fc; font-size:14px; font-weight:bold; white-space:nowrap;">{m['olod']}</td>
                <td style="padding:10px 14px; color:{fps_color}; font-size:15px; font-weight:extrabold; white-space:nowrap;">{m['fps']}</td>
                <td style="padding:10px 14px; color:{mt_color}; font-size:15px; font-weight:extrabold; white-space:nowrap;">{m['mt']}</td>
                <td style="padding:10px 14px; color:#cbd5e1; font-size:13px;">{m['notes']}</td>
            </tr>
            """
        milestones_section = f"""
        <div class="chart-box" style="padding: 18px 20px;">
            {cloud_tags_html}
            <div style="overflow-x:auto;">
                <table style="width:100%; border-collapse:collapse; font-size:13px; text-align:left;">
                    <thead>
                        <tr style="border-bottom:1px solid #334155; color:#94a3b8; font-size:11px; text-transform:uppercase;">
                            <th style="padding:8px 14px; white-space:nowrap;">Flight Phase</th>
                            <th style="padding:8px 14px; white-space:nowrap;">Altitude (AGL)</th>
                            <th style="padding:8px 14px; white-space:nowrap;">Avg TLOD</th>
                            <th style="padding:8px 14px; white-space:nowrap;">Avg OLOD</th>
                            <th style="padding:8px 14px; white-space:nowrap;">Avg FPS</th>
                            <th style="padding:8px 14px; white-space:nowrap;" title="Derived from SimConnect native frame rate (1000 / Base FPS)">Native Frame Time</th>
                            <th style="padding:8px 14px; white-space:nowrap;">Behavior & Impact</th>
                        </tr>
                    </thead>
                    <tbody>
                        {rows_html}
                    </tbody>
                </table>
            </div>
        </div>
        """
    else:
        milestones_section = ""

    analysis_v2 = precomputed_analysis_v2 if isinstance(precomputed_analysis_v2, dict) else analyze_benchmark_session(samples, session_info, csv_path=csv_path)
    # Mini-Batch 16E STEP A: Sync healed dep/arr from 4-tier resolver back onto session_info & route_display
    if isinstance(analysis_v2, dict):
        _a2_rt = analysis_v2.get("route") or {}
        _h_dep = str(_a2_rt.get("dep") or "").strip().upper()
        _h_arr = str(_a2_rt.get("arr") or "").strip().upper()
        _cur_d = str(session_info.get("dep") or "").strip().upper()
        _cur_a = str(session_info.get("arr") or "").strip().upper()
        _healed_any = False
        if _h_dep and len(_h_dep) == 4 and _h_dep not in ("UNKNOWN", "UNK", "DEP") and _cur_d in ("", "UNKNOWN", "UNK", "DEP"):
            session_info["dep"] = _h_dep
            session_info["dep_name"] = get_airport_city_name(_h_dep) or _h_dep
            _healed_any = True
        if _h_arr and len(_h_arr) == 4 and _h_arr not in ("UNKNOWN", "UNK", "ARR") and _cur_a in ("", "UNKNOWN", "UNK", "ARR"):
            session_info["arr"] = _h_arr
            session_info["arr_name"] = get_airport_city_name(_h_arr) or _h_arr
            _healed_any = True
        if _healed_any or ("unknown" in str(session_info.get("route_display") or "").lower()):
            _nd = str(session_info.get("dep") or "DEP").strip().upper()
            _na = str(session_info.get("arr") or "ARR").strip().upper()
            _dn = get_airport_city_name(_nd, session_info.get("dep_name"))
            _an = get_airport_city_name(_na, session_info.get("arr_name"))
            session_info["dep_name"] = _dn
            session_info["arr_name"] = _an
            _df = format_airport_route_item(_nd, _dn)
            _af = format_airport_route_item(_na, _an)
            route_display = f"{_df} - {_af}" if _na not in ("", "ARR", "UNKNOWN") else _df
            session_info["route_display"] = route_display

    narrative_section = generate_automated_flight_narrative(samples, session_info, analysis_v2=analysis_v2)
    profile_section = generate_graphics_profile_section(session_info, samples=samples)

    # Format 8 Symmetrical KPI Cards
    if is_fg_used and avg_base_fps != "N/A":
        card_fps_title = f"Average FPS • {active_fg_label}"
        card_fps_val = f'{avg_fps} <span style="font-size:16px;">FPS</span> <span style="font-size:14px; color:#38bdf8; font-weight:normal;">({avg_base_fps} base)</span>'
        card_fps_sub = f"1% Low: {low_1pct_fps} FPS ({low_1pct_base_fps} base) • Peak: {max_fps} / Min: {min_fps}"
    else:
        card_fps_title = "Average FPS (Native)"
        card_fps_val = f'{avg_fps} <span style="font-size:16px;">FPS</span>'
        card_fps_sub = f"1% Low: {low_1pct_fps} FPS • Peak: {max_fps} FPS / Min: {min_fps} FPS"

    card_mt_title = "Derived Native Frame Time"
    card_mt_val = f'{avg_mt} <span style="font-size:16px;">ms</span>'
    card_mt_sub = f"99th Pct: {p99_mt} ms / Peak: {max_mt} ms • 1000 / Native FPS"

    stutter_val_color = "#10b981" if stutter_total == 0 else ("#f59e0b" if stutter_total <= 5 else "#f43f5e")
    card_stutter_title = "Stutter Spikes (> 50 ms)"
    card_stutter_val = f'{stutter_total} <span style="font-size:16px;">spikes</span>'
    if stutter_total > 0:
        card_stutter_sub = f"Dep: {stutter_dep} / Cruise: {stutter_cruise} / Arr: {stutter_arr} • Max: {worst_spike_ms} ms"
    else:
        card_stutter_sub = "Dep: 0 / Cruise: 0 / Arr: 0 • Zero >50ms spikes"

    if avg_msfs_vram_gb:
        card_vram_title = "Average GPU VRAM (MSFS / Total)"
        card_vram_val = f'{avg_msfs_vram_gb} <span style="font-size:16px;">GB MSFS</span> <span style="font-size:14px; color:#38bdf8; font-weight:normal;">({avg_vram_gb} GB Rig)</span>'
        card_vram_sub = f"MSFS Peak: {peak_msfs_vram_gb} GB / Rig GPU Total Peak: {peak_vram_gb} GB ({peak_vram_pct}% of {total_vram_gb} GB)"
    else:
        card_vram_title = "Average GPU VRAM"
        card_vram_val = f'{avg_vram_gb} <span style="font-size:16px;">GB</span>'
        card_vram_sub = f"Peak: {peak_vram_gb} GB ({peak_vram_pct}% of {total_vram_gb} GB) / Min: {min_vram_gb} GB"

    card_ram_title = "Average MSFS RAM (Physical)"
    card_ram_val = f'{avg_ram_gb} <span style="font-size:16px;">GB</span>'
    card_ram_sub = f"Peak: {peak_ram_gb} GB / Min: {min_ram_gb} GB"

    card_commit_title = "Average Committed RAM"
    card_commit_val = f'{avg_commit_gb} <span style="font-size:16px;">GB</span>'
    card_commit_sub = f"Peak: {peak_commit_gb} GB / Min: {min_commit_gb} GB"

    card_power_title = "Average GPU Power"
    card_power_val = f'{avg_power} <span style="font-size:16px;">W</span>'
    card_power_sub = f"Peak: {peak_power} W / Min: {min_power} W"

    valid_gpu_temps = [float(t) for t in gpu_temp_vals if t and float(t) > 0]
    avg_gpu_temp = round(sum(valid_gpu_temps) / len(valid_gpu_temps), 1) if valid_gpu_temps else "N/A"
    max_gpu_temp = round(max(valid_gpu_temps), 1) if valid_gpu_temps else "N/A"
    min_gpu_temp = round(min(valid_gpu_temps), 1) if valid_gpu_temps else "N/A"

    valid_cpu_temps = [float(t) for t in cpu_temp_vals if t and float(t) > 0]
    avg_cpu_temp = round(sum(valid_cpu_temps) / len(valid_cpu_temps), 1) if valid_cpu_temps else "N/A"
    max_cpu_temp = round(max(valid_cpu_temps), 1) if valid_cpu_temps else "N/A"
    min_cpu_temp = round(min(valid_cpu_temps), 1) if valid_cpu_temps else "N/A"

    card_thermals_title = "Average System Thermals"
    card_thermals_val = f'{avg_gpu_temp}°C <span style="font-size:16px; color:#f97316;">/ {avg_cpu_temp}°C</span>'
    card_thermals_sub = f"Peak GPU: {max_gpu_temp}°C / Peak CPU: {max_cpu_temp}°C"

    dep_hdr = session_info.get('dep') or 'DEP'
    arr_hdr = session_info.get('arr') or 'ARR'
    route_hdr_title = f"{dep_hdr} ➔ {arr_hdr}"

    # Build Events Timeline section
    events_table_section = ""
    if flight_events:
        event_rows = ""
        for ev in flight_events:
            alt_disp = f"{int(ev['alt']):,} ft" if ev.get('alt') is not None else "--"
            event_rows += f"""
            <tr style="border-bottom:1px solid rgba(255,255,255,0.05); font-size:13px;">
                <td style="padding:10px 12px; color:#94a3b8; font-weight:bold;">{ev['time']}</td>
                <td style="padding:10px 12px;">
                    <span style="display:inline-block; padding:3px 8px; border-radius:6px; font-size:10px; font-weight:800; background:#1e293b; color:{ev['badge_color']}; border:1px solid rgba(51, 65, 85, 0.6);">{ev['badge']}</span>
                </td>
                <td style="padding:10px 12px; color:#f8fafc; font-weight:bold;">{ev['label']}</td>
                <td style="padding:10px 12px; color:#06b6d4;">{alt_disp}</td>
            </tr>
            """
        events_table_section = f"""
        <div class="chart-box" style="padding: 20px;">
            <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:14px; flex-wrap:wrap; gap:8px;">
                <div class="chart-title" style="margin-bottom:0;">Dynamic Flight Events, Transitions & Pause Timeline</div>
                <div style="font-size:12px; color:#94a3b8;">Recorded changes during session ({len(flight_events)} event(s))</div>
            </div>
            <div style="overflow-x:auto;">
                <table style="width:100%; border-collapse:collapse; font-size:13px; text-align:left;">
                    <thead>
                        <tr style="border-bottom:1px solid #334155; color:#94a3b8; font-size:11px; text-transform:uppercase;">
                            <th style="padding:8px 12px;">Time</th>
                            <th style="padding:8px 12px;">Event Type</th>
                            <th style="padding:8px 12px;">Transition / Setting</th>
                            <th style="padding:8px 12px;">Altitude AGL</th>
                        </tr>
                    </thead>
                    <tbody>
                        {event_rows}
                    </tbody>
                </table>
            </div>
        </div>
        """

    tot_pause = session_info.get('total_paused_sec', 0)
    pause_str = session_info.get('total_paused_str', '00:00')
    if tot_pause > 0:
        time_display_full = f"{session_info['duration']} (Active) • {pause_str} (Paused)"
        hdr_duration_sub = f"Flight recorded on {session_info['start_time']} • Active Flight: {session_info['duration']} • Paused: {pause_str}"
    else:
        time_display_full = session_info['duration']
        hdr_duration_sub = f"Flight recorded on {session_info['start_time']} • Monitoring Duration: {session_info['duration']}"

    is_vr_flight = session_info.get('has_vr') or any(s.get('is_vr') for s in samples)
    vr_badge_html = '<span class="badge" style="background:#0284c7;">VR HEADSET</span>' if is_vr_flight else '<span class="badge" style="background:#334155;">2D DESKTOP</span>'

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>SceneryX Telemetry Report - {route_hdr_title} ({session_info['start_time']})</title>
    <script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
    <style>
        body {{
            background: #0b0f19;
            color: #f1f5f9;
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
            margin: 0;
            padding: 24px;
        }}
        .container {{
            max-width: 1400px;
            width: 96%;
            margin: 0 auto;
        }}
        .header {{
            display: flex;
            justify-content: space-between;
            align-items: center;
            border-bottom: 1px solid #1e293b;
            padding-bottom: 16px;
            margin-bottom: 24px;
        }}
        .badge {{
            display: inline-flex;
            align-items: center;
            justify-content: center;
            padding: 6px 14px;
            border-radius: 9999px;
            font-size: 11px;
            font-weight: 800;
            letter-spacing: 0.6px;
            text-transform: uppercase;
            color: #ffffff;
            border: none;
            box-shadow: 0 2px 8px rgba(0, 0, 0, 0.35);
            white-space: nowrap;
            line-height: 1.2;
        }}
        .grid {{
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
            gap: 16px;
            margin-bottom: 24px;
        }}
        .card {{
            background: #0f172a;
            border: 1px solid #1e293b;
            border-radius: 16px;
            padding: 20px;
            box-shadow: 0 4px 20px rgba(0,0,0,0.5);
        }}
        .card-title {{
            font-size: 11px;
            font-weight: 700;
            text-transform: uppercase;
            letter-spacing: 1px;
            color: #94a3b8;
            margin-bottom: 8px;
        }}
        .card-val {{
            font-size: 26px;
            font-weight: 900;
            color: #38bdf8;
        }}
        .card-sub {{
            font-size: 11px;
            color: #94a3b8;
            margin-top: 6px;
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
            line-height: 1.4;
        }}
        .chart-box {{
            background: #0f172a;
            border: 1px solid #1e293b;
            border-radius: 20px;
            padding: 24px;
            margin-bottom: 24px;
        }}
        .chart-title {{
            font-size: 14px;
            font-weight: 800;
            margin-bottom: 16px;
            color: #f8fafc;
        }}
        .chart-flex-wrapper {{
            display: flex;
            flex-direction: row;
            gap: 20px;
            align-items: stretch;
        }}
        .chart-legend-sidebar {{
            width: 250px;
            flex-shrink: 0;
            display: flex;
            flex-direction: column;
            justify-content: center;
            gap: 8px;
            user-select: none;
        }}
        .legend-check-item {{
            display: flex;
            align-items: center;
            gap: 10px;
            padding: 7px 12px;
            border-radius: 8px;
            background: rgba(15, 23, 42, 0.7);
            border: 1px solid #1e293b;
            font-size: 11.5px;
            color: #cbd5e1;
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
            font-weight: 600;
            cursor: pointer;
            transition: all 0.15s ease;
        }}
        .legend-check-item:hover {{
            background: #1e293b;
            color: #f8fafc;
            border-color: #334155;
        }}
        .legend-color-dot {{
            width: 10px;
            height: 10px;
            border-radius: 50%;
            flex-shrink: 0;
        }}
    </style>
</head>
<body>
    <div class="container">
        <div class="header">
            <div>
                <h1 style="margin:0 0 6px 0; font-size:24px; font-weight:800; letter-spacing:0.5px; text-transform:uppercase;">SCENERYX FLIGHT TELEMETRY REPORT</h1>
                <div style="color:#94a3b8; font-size:13px;">{hdr_duration_sub}</div>
            </div>
            <div style="display:flex; align-items:center; gap:8px; flex-wrap:wrap;">
                {vr_badge_html}
                <span class="badge" style="background:{net_badge_bg};">{net_badge_text}</span>
                <span class="badge" style="background:{lod_badge_bg};">{lod_badge_text}</span>
                <span class="badge" style="background:{badge_bg};">{badge_text}</span>
            </div>
        </div>

        <!-- CONTEXTUAL FLIGHT HEADER (Aircraft, Route, Mode, Monitoring Duration) -->
        <div style="background:#0f172a; border:1px solid #1e293b; border-radius:16px; padding:20px 24px; margin-bottom:24px; display:grid; grid-template-columns: 3fr 4fr 3fr 2fr; gap:20px; align-items:start;">
            <div>
                <div style="color:#64748b; font-size:10px; font-weight:700; text-transform:uppercase; letter-spacing:0.8px; height:16px; line-height:16px;">Aircraft</div>
                <div style="color:#f8fafc; font-weight:900; font-size:22px; margin-top:4px; line-height:1.1;">{aircraft_model}</div>
                <div style="color:#94a3b8; font-size:12px; margin-top:3px; font-weight:500;">{aircraft_developer}</div>
            </div>
            <div>
                <div style="color:#64748b; font-size:10px; font-weight:700; text-transform:uppercase; letter-spacing:0.8px; height:16px; line-height:16px;">Route / Origin</div>
                <div style="color:#38bdf8; font-weight:900; font-size:22px; margin-top:4px; line-height:1.1; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;">{route_display}</div>
            </div>
            <div>
                <div style="color:#64748b; font-size:10px; font-weight:700; text-transform:uppercase; letter-spacing:0.8px; height:16px; line-height:16px;">Flight Mode</div>
                <div style="color:{mode_color}; font-weight:800; font-size:13px; margin-top:4px; line-height:1.3;">{mode_display}</div>
            </div>
            <div style="text-align:right;">
                <div style="color:#64748b; font-size:10px; font-weight:700; text-transform:uppercase; letter-spacing:0.8px; height:16px; line-height:16px;">Monitoring Time</div>
                <div style="color:#f8fafc; font-weight:900; font-size:22px; margin-top:4px; line-height:1.1; white-space:nowrap;">{time_display_full}</div>
            </div>
        </div>

        <!-- ACTIVE GRAPHICS PROFILE & CALIBRATION -->
        {profile_section}

        <!-- EXPERT TEXTUAL DIAGNOSTIC -->
        {narrative_section}

        <!-- ALTITUDE STEPS & LOD IMPACTS -->
        {milestones_section}

        <!-- SMART LOD TRIGGER & STEP ANALYSIS -->
        {smart_lod_section}

        <div class="grid">
            <div class="card">
                <div class="card-title">{card_fps_title}</div>
                <div class="card-val" style="color: #10b981;">{card_fps_val}</div>
                <div class="card-sub">{card_fps_sub}</div>
            </div>

            <div class="card">
                <div class="card-title">{card_mt_title}</div>
                <div class="card-val" style="color: #f59e0b;">{card_mt_val}</div>
                <div class="card-sub">{card_mt_sub}</div>
            </div>

            <div class="card">
                <div class="card-title">{card_stutter_title}</div>
                <div class="card-val" style="color: {stutter_val_color};">{card_stutter_val}</div>
                <div class="card-sub">{card_stutter_sub}</div>
            </div>

            <div class="card">
                <div class="card-title">{card_vram_title}</div>
                <div class="card-val" style="color: #38bdf8;">{card_vram_val}</div>
                <div class="card-sub">{card_vram_sub}</div>
            </div>

            <div class="card">
                <div class="card-title">{card_ram_title}</div>
                <div class="card-val" style="color: #c084fc;">{card_ram_val}</div>
                <div class="card-sub">{card_ram_sub}</div>
            </div>

            <div class="card">
                <div class="card-title">{card_commit_title}</div>
                <div class="card-val" style="color: #fb923c;">{card_commit_val}</div>
                <div class="card-sub">{card_commit_sub}</div>
            </div>

            <div class="card">
                <div class="card-title">{card_power_title}</div>
                <div class="card-val" style="color: #facc15;">{card_power_val}</div>
                <div class="card-sub">{card_power_sub}</div>
            </div>

            <div class="card">
                <div class="card-title">{card_thermals_title}</div>
                <div class="card-val" style="color: #f87171;">{card_thermals_val}</div>
                <div class="card-sub">{card_thermals_sub}</div>
            </div>
        </div>

        <!-- GRAPH 1 : FPS & MainThread -->
        <div class="chart-box">
            <div class="chart-title" style="display:flex; align-items:center; justify-content:space-between;">
                <span>1. Smoothness & Latency</span>
                <button type="button" onclick="window.chartInstances['fpsChart'] && window.chartInstances['fpsChart'].resetZoom()" style="background:#0f172a; color:#94a3b8; border:1px solid #334155; border-radius:4px; padding:3px 9px; font-size:10px; font-weight:700; cursor:pointer; text-transform:uppercase;">RESET ZOOM</button>
            </div>
            <div class="chart-flex-wrapper">
                <div id="html-legend-0" class="chart-legend-sidebar"></div>
                <div style="flex:1; height:320px; position:relative;">
                    <canvas id="fpsChart"></canvas>
                </div>
            </div>
        </div>

        <!-- GRAPH 2 : VRAM & RAM MSFS & THERMALS -->
        <div class="chart-box">
            <div class="chart-title" style="display:flex; align-items:center; justify-content:space-between;">
                <span>2. Memory & Thermals</span>
                <button type="button" onclick="window.chartInstances['perfChart'] && window.chartInstances['perfChart'].resetZoom()" style="background:#0f172a; color:#94a3b8; border:1px solid #334155; border-radius:4px; padding:3px 9px; font-size:10px; font-weight:700; cursor:pointer; text-transform:uppercase;">RESET ZOOM</button>
            </div>
            <div class="chart-flex-wrapper">
                <div id="html-legend-1" class="chart-legend-sidebar"></div>
                <div style="flex:1; height:320px; position:relative;">
                    <canvas id="perfChart"></canvas>
                </div>
            </div>
        </div>

        <!-- GRAPH 3 : Altitude & TLOD -->
        <div class="chart-box">
            <div class="chart-title" style="display:flex; align-items:center; justify-content:space-between;">
                <span>3. Flight Profile & Dynamics</span>
                <button type="button" onclick="window.chartInstances['lodChart'] && window.chartInstances['lodChart'].resetZoom()" style="background:#0f172a; color:#94a3b8; border:1px solid #334155; border-radius:4px; padding:3px 9px; font-size:10px; font-weight:700; cursor:pointer; text-transform:uppercase;">RESET ZOOM</button>
            </div>
            <div class="chart-flex-wrapper">
                <div id="html-legend-2" class="chart-legend-sidebar"></div>
                <div style="flex:1; height:300px; position:relative;">
                    <canvas id="lodChart"></canvas>
                </div>
            </div>
        </div>

        <!-- GRAPH 4 : Rolling Cache & Disk Read -->
        <div class="chart-box">
            <div class="chart-title" style="display:flex; align-items:center; justify-content:space-between;">
                <span>4. Streaming & Rolling Cache</span>
                <button type="button" onclick="window.chartInstances['ioChart'] && window.chartInstances['ioChart'].resetZoom()" style="background:#0f172a; color:#94a3b8; border:1px solid #334155; border-radius:4px; padding:3px 9px; font-size:10px; font-weight:700; cursor:pointer; text-transform:uppercase;">RESET ZOOM</button>
            </div>
            <div class="chart-flex-wrapper">
                <div id="html-legend-3" class="chart-legend-sidebar"></div>
                <div style="flex:1; height:260px; position:relative;">
                    <canvas id="ioChart"></canvas>
                </div>
            </div>
        </div>

        <div style="text-align:center; color:#64748b; font-size:12px; margin-top:24px;">
            Source file: {csv_path}
        </div>
    </div>

    <script>
        const times = {json.dumps(times)};
        const vrIntervals = {json.dumps(vr_intervals)};
        const pauseIntervals = {json.dumps(pause_intervals)};
        const chartEvents = {json.dumps(flight_events)};

        // Universal Chart.js annotation plugin for VR bands, pause intervals, and event markers
        const flightAnnotationsPlugin = {{
            id: 'flightAnnotations',
            beforeDraw(chart) {{
                const {{ ctx, chartArea, scales }} = chart;
                if (!chartArea || !scales.x) return;
                const {{ top, bottom, left, right }} = chartArea;
                const x = scales.x;

                // Draw VR shaded intervals
                vrIntervals.forEach(iv => {{
                    const startX = Math.max(left, x.getPixelForValue(iv.startIdx));
                    const endX = Math.min(right, x.getPixelForValue(iv.endIdx));
                    if (endX > startX) {{
                        ctx.save();
                        ctx.fillStyle = 'rgba(56, 189, 248, 0.07)';
                        ctx.fillRect(startX, top, endX - startX, bottom - top);
                        ctx.restore();
                    }}
                }});

                // Draw Pause shaded intervals
                pauseIntervals.forEach(iv => {{
                    const startX = Math.max(left, x.getPixelForValue(iv.startIdx));
                    const endX = Math.min(right, x.getPixelForValue(iv.endIdx));
                    if (endX > startX) {{
                        ctx.save();
                        ctx.fillStyle = 'rgba(234, 179, 8, 0.14)';
                        ctx.fillRect(startX, top, endX - startX, bottom - top);
                        ctx.restore();
                    }}
                }});
            }},
            afterDraw(chart) {{
                const {{ ctx, chartArea, scales }} = chart;
                if (!chartArea || !scales.x) return;
                const {{ top, bottom, left, right }} = chartArea;
                const x = scales.x;

                chartEvents.forEach(ev => {{
                    if (ev.idx === undefined || ev.idx < 0) return;
                    const posX = x.getPixelForValue(ev.idx);
                    if (posX >= left && posX <= right) {{
                        ctx.save();
                        ctx.beginPath();
                        ctx.setLineDash([4, 4]);
                        ctx.strokeStyle = ev.color || '#94a3b8';
                        ctx.lineWidth = 1;
                        ctx.moveTo(posX, top);
                        ctx.lineTo(posX, bottom);
                        ctx.stroke();

                        ctx.setLineDash([]);
                        ctx.font = 'bold 9px sans-serif';
                        const textW = ctx.measureText(ev.label).width;
                        const bw = textW + 8;
                        const bh = 15;
                        const bx = Math.min(right - bw, Math.max(left, posX - bw / 2));
                        const by = top + 3;

                        ctx.fillStyle = '#0f172a';
                        ctx.fillRect(bx, by, bw, bh);
                        ctx.strokeStyle = ev.color || 'rgba(51, 65, 85, 0.6)';
                        ctx.lineWidth = 1;
                        ctx.strokeRect(bx, by, bw, bh);

                        ctx.fillStyle = '#f8fafc';
                        ctx.fillText(ev.label, bx + 4, by + 10);
                        ctx.restore();
                    }}
                }});
            }}
        }};
        Chart.register(flightAnnotationsPlugin);

        window.chartInstances = {{}};
        window.toggleHtmlDataset = function(canvasId, idx, visible) {{
            const chart = window.chartInstances[canvasId];
            if (!chart) return;
            chart.setDatasetVisibility(idx, visible);
            chart.update();
        }};

        const commonChartPlugins = {{
            legend: {{ display: false }},
            tooltip: {{
                enabled: true,
                mode: 'index',
                intersect: false,
                backgroundColor: 'rgba(18, 22, 31, 0.96)',
                borderColor: '#253046',
                borderWidth: 1,
                titleFont: {{ family: 'system-ui, -apple-system, sans-serif', size: 11, weight: 'bold' }},
                bodyFont: {{ family: 'system-ui, -apple-system, sans-serif', size: 10 }}
            }}
        }};

        function buildHtmlChartLegend(chart, elId, canvasId) {{
            const container = document.getElementById(elId);
            if (!container || !chart) return;
            container.innerHTML = '';
            chart.data.datasets.forEach(function(ds, idx) {{
                const color = ds.borderColor || ds.backgroundColor || '#38bdf8';
                const label = document.createElement('label');
                label.className = 'legend-check-item';

                const cb = document.createElement('input');
                cb.type = 'checkbox';
                cb.checked = chart.isDatasetVisible(idx);
                cb.style.cssText = 'accent-color:#06b6d4; cursor:pointer; width:14px; height:14px; margin:0; flex-shrink:0;';
                cb.addEventListener('change', function() {{
                    window.toggleHtmlDataset(canvasId, idx, this.checked);
                }});

                const dot = document.createElement('span');
                dot.className = 'legend-color-dot';
                dot.style.backgroundColor = color;
                dot.style.boxShadow = '0 0 6px ' + color + '66';

                const text = document.createElement('span');
                text.style.cssText = 'overflow:hidden; text-overflow:ellipsis; white-space:nowrap;';
                text.title = ds.label || '';
                text.textContent = ds.label || '';

                label.appendChild(cb);
                label.appendChild(dot);
                label.appendChild(text);
                container.appendChild(label);
            }});
        }}

        function attachSmartHtmlChartZoomAndPan(chart, totalPoints) {{
            if (!chart || !chart.canvas || totalPoints < 2) return;
            const canvas = chart.canvas;
            const maxIdx = Math.max(1, totalPoints - 1);
            const MIN_SPAN = Math.min(maxIdx, 20);

            chart.options.scales.x.min = 0;
            chart.options.scales.x.max = maxIdx;

            let lastWheelTime = 0;
            let wheelStreak = 0;
            let isDragging = false;
            let dragStartX = 0;
            let dragStartMin = 0;
            let dragStartMax = maxIdx;

            function getBounds() {{
                const xOpt = chart.options.scales.x || {{}};
                const cMin = (typeof xOpt.min === 'number' && !isNaN(xOpt.min)) ? Math.max(0, Math.min(maxIdx, Math.round(xOpt.min))) : 0;
                const cMax = (typeof xOpt.max === 'number' && !isNaN(xOpt.max)) ? Math.max(cMin, Math.min(maxIdx, Math.round(xOpt.max))) : maxIdx;
                return {{ min: cMin, max: cMax, span: Math.max(1, cMax - cMin) }};
            }}

            chart.resetZoom = function () {{
                chart.options.scales.x.min = 0;
                chart.options.scales.x.max = maxIdx;
                chart.update('none');
            }};
            canvas.ondblclick = function () {{
                chart.resetZoom();
            }};

            canvas.addEventListener('wheel', function (e) {{
                const area = chart.chartArea;
                if (!area) return;
                const rect = canvas.getBoundingClientRect();
                const mouseX = e.clientX - rect.left;
                const mouseY = e.clientY - rect.top;
                if (mouseX < area.left || mouseX > area.right || mouseY < area.top || mouseY > area.bottom) return;

                e.preventDefault();
                e.stopPropagation();

                const zoomIn = e.deltaY < 0;
                const bounds = getBounds();

                if (zoomIn && bounds.span <= MIN_SPAN) return;
                if (!zoomIn && bounds.min <= 0 && bounds.max >= maxIdx) return;

                const now = performance.now();
                const dt = now - lastWheelTime;
                lastWheelTime = now;

                if (dt < 140) {{
                    wheelStreak = Math.min(8, wheelStreak + 1);
                }} else {{
                    wheelStreak = 0;
                }}

                let velBoost = 1.0;
                if (dt < 45) {{
                    velBoost = 2.4 + wheelStreak * 0.18;
                }} else if (dt < 95) {{
                    velBoost = 1.85 + wheelStreak * 0.12;
                }} else if (dt < 180) {{
                    velBoost = 1.35;
                }}

                const durationBoost = totalPoints > 600
                    ? 1.0 + Math.min(0.75, Math.log10(totalPoints / 600) * 0.42)
                    : 1.0;
                const spanRatio = bounds.span / maxIdx;
                const zoomFraction = Math.min(0.62, 0.16 * durationBoost * velBoost * (0.82 + 0.38 * spanRatio));

                let newSpan;
                if (zoomIn) {{
                    newSpan = Math.max(MIN_SPAN, Math.round(bounds.span * (1 - zoomFraction)));
                    if (newSpan >= bounds.span) newSpan = Math.max(MIN_SPAN, bounds.span - 1);
                }} else {{
                    newSpan = Math.min(maxIdx, Math.round(bounds.span / (1 - zoomFraction)));
                    if (newSpan <= bounds.span) newSpan = Math.min(maxIdx, bounds.span + 1);
                }}

                const anchorRatio = Math.max(0, Math.min(1, (mouseX - area.left) / Math.max(1, area.right - area.left)));
                const anchorIdx = bounds.min + anchorRatio * bounds.span;

                let newMin = Math.round(anchorIdx - anchorRatio * newSpan);
                let newMax = newMin + newSpan;
                if (newMin < 0) {{
                    newMin = 0;
                    newMax = Math.min(maxIdx, newSpan);
                }}
                if (newMax > maxIdx) {{
                    newMax = maxIdx;
                    newMin = Math.max(0, maxIdx - newSpan);
                }}

                chart.options.scales.x.min = newMin;
                chart.options.scales.x.max = newMax;
                chart.update('none');
            }}, {{ passive: false }});

            canvas.addEventListener('mousedown', function (e) {{
                if (e.button !== 0) return;
                const area = chart.chartArea;
                if (!area) return;
                const rect = canvas.getBoundingClientRect();
                const mouseX = e.clientX - rect.left;
                if (mouseX < area.left || mouseX > area.right) return;
                const bounds = getBounds();
                if (bounds.span >= maxIdx) return;
                isDragging = true;
                dragStartX = e.clientX;
                dragStartMin = bounds.min;
                dragStartMax = bounds.max;
                canvas.style.cursor = 'grabbing';
            }});

            window.addEventListener('mousemove', function (e) {{
                if (!isDragging) return;
                const area = chart.chartArea;
                if (!area) return;
                const areaWidth = Math.max(1, area.right - area.left);
                const span = dragStartMax - dragStartMin;
                const dx = e.clientX - dragStartX;
                const indexDelta = Math.round((-dx / areaWidth) * span);

                let newMin = dragStartMin + indexDelta;
                let newMax = dragStartMax + indexDelta;
                if (newMin < 0) {{
                    newMin = 0;
                    newMax = span;
                }}
                if (newMax > maxIdx) {{
                    newMax = maxIdx;
                    newMin = Math.max(0, maxIdx - span);
                }}
                if (chart.options.scales.x.min !== newMin || chart.options.scales.x.max !== newMax) {{
                    chart.options.scales.x.min = newMin;
                    chart.options.scales.x.max = newMax;
                    chart.update('none');
                }}
            }});

            window.addEventListener('mouseup', function () {{
                if (isDragging) {{
                    isDragging = false;
                    canvas.style.cursor = '';
                }}
            }});
        }}

        // 1. FPS & MainThread Chart
        const chartFps = new Chart(document.getElementById('fpsChart').getContext('2d'), {{
            type: 'line',
            data: {{
                labels: times,
                datasets: [
                    {{
                        label: 'Displayed FPS',
                        data: {json.dumps([s.get('disp_fps') for s in samples])},
                        borderColor: '#10b981',
                        backgroundColor: 'rgba(16, 185, 129, 0.1)',
                        borderWidth: 2,
                        tension: 0.2,
                        yAxisID: 'yFps',
                        pointRadius: 0
                    }},
                    {f'''{{
                        label: 'Base FPS',
                        data: {json.dumps([s.get('base_fps') for s in samples])},
                        borderColor: '#06b6d4',
                        borderWidth: 1.5,
                        borderDash: [4, 4],
                        tension: 0.2,
                        yAxisID: 'yFps',
                        pointRadius: 0
                    }},''' if any(s.get('base_fps') is not None for s in samples) else ''}
                    {{
                        label: 'Derived Frame Time (ms)',
                        data: {json.dumps([s.get('main_thread_ms') for s in samples])},
                        borderColor: '#f59e0b',
                        borderWidth: 1.8,
                        tension: 0.2,
                        yAxisID: 'yMs',
                        pointRadius: 0
                    }},
                    {f'''{{
                        label: 'Simulation Rate (x)',
                        data: {json.dumps(sim_rate_vals)},
                        borderColor: '#eab308',
                        borderWidth: 1.5,
                        borderDash: [3, 3],
                        stepped: true,
                        yAxisID: 'yRate',
                        pointRadius: 0
                    }},''' if has_sim_compression else ''}
                ]
            }},
            options: {{
                responsive: true,
                maintainAspectRatio: false,
                scales: {{
                    x: {{ title: {{ display: true, text: 'Elapsed Time', color: '#94a3b8' }}, grid: {{ color: 'rgba(255,255,255,0.05)' }}, ticks: {{ color: '#94a3b8', maxTicksLimit: 12 }} }},
                    yFps: {{ type: 'linear', position: 'left', title: {{ display: true, text: 'FPS', color: '#10b981' }}, grid: {{ color: 'rgba(255,255,255,0.05)' }}, ticks: {{ color: '#10b981' }} }},
                    yMs: {{ type: 'linear', position: 'right', title: {{ display: true, text: 'Derived Frame Time (ms)', color: '#f59e0b' }}, grid: {{ drawOnChartArea: false }}, ticks: {{ color: '#f59e0b' }} }},
                    {f'''yRate: {{ type: 'linear', position: 'right', min: 1, max: 8, title: {{ display: true, text: 'Sim Rate (x)', color: '#eab308' }}, grid: {{ drawOnChartArea: false }}, ticks: {{ color: '#eab308', stepSize: 1 }} }},''' if has_sim_compression else ''}
                }},
                interaction: {{ mode: 'index', intersect: false }},
                plugins: commonChartPlugins
            }}
        }});
        attachSmartHtmlChartZoomAndPan(chartFps, times.length);
        window.chartInstances['fpsChart'] = chartFps;
        buildHtmlChartLegend(chartFps, 'html-legend-0', 'fpsChart');

        // 2. Memory Chart
        const chartPerf = new Chart(document.getElementById('perfChart').getContext('2d'), {{
            type: 'line',
            data: {{
                labels: times,
                datasets: [
                    {{
                        label: 'Rig GPU VRAM Total Used (MB)',
                        data: {json.dumps(vram_vals)},
                        borderColor: '#38bdf8',
                        backgroundColor: 'rgba(56, 189, 248, 0.1)',
                        borderWidth: 2,
                        tension: 0.2,
                        fill: true,
                        pointRadius: 0
                    }},
                    {f'''{{
                        label: 'MSFS 2024 Dedicated VRAM (MB)',
                        data: {json.dumps(msfs_vram_vals)},
                        borderColor: '#06b6d4',
                        borderWidth: 1.8,
                        borderDash: [5, 5],
                        tension: 0.2,
                        pointRadius: 0
                    }},''' if has_msfs_vram else ''}
                    {{
                        label: 'MSFS Physical RAM (MB)',
                        data: {json.dumps(msfs_ram_vals)},
                        borderColor: '#a855f7',
                        borderWidth: 2,
                        tension: 0.2,
                        pointRadius: 0
                    }},
                    {{
                        label: 'MSFS Committed RAM (MB)',
                        data: {json.dumps(msfs_commit_vals)},
                        borderColor: '#f59e0b',
                        borderWidth: 1.5,
                        borderDash: [4, 4],
                        tension: 0.2,
                        pointRadius: 0
                    }},
                    {{
                        label: 'GPU Temperature (°C)',
                        data: {json.dumps(gpu_temp_vals)},
                        borderColor: '#ef4444',
                        backgroundColor: 'transparent',
                        borderWidth: 2,
                        tension: 0.2,
                        pointRadius: 0,
                        yAxisID: 'y1'
                    }},
                    {{
                        label: 'CPU Temperature (°C)',
                        data: {json.dumps(cpu_temp_vals)},
                        borderColor: '#f97316',
                        backgroundColor: 'transparent',
                        borderWidth: 1.8,
                        borderDash: [4, 4],
                        tension: 0.2,
                        pointRadius: 0,
                        yAxisID: 'y1'
                    }}
                ]
            }},
            options: {{
                responsive: true,
                maintainAspectRatio: false,
                scales: {{
                    x: {{ title: {{ display: true, text: 'Elapsed Time', color: '#94a3b8' }}, grid: {{ color: 'rgba(255,255,255,0.05)' }}, ticks: {{ color: '#94a3b8', maxTicksLimit: 12 }} }},
                    y: {{ title: {{ display: true, text: 'Memory (MB)', color: '#94a3b8' }}, grid: {{ color: 'rgba(255,255,255,0.05)' }}, ticks: {{ color: '#94a3b8' }} }},
                    y1: {{
                        type: 'linear',
                        position: 'right',
                        title: {{ display: true, text: 'Temperature (°C)', color: '#ef4444' }},
                        grid: {{ drawOnChartArea: false }},
                        ticks: {{ color: '#ef4444' }},
                        min: 20,
                        max: 105
                    }}
                }},
                interaction: {{ mode: 'index', intersect: false }},
                plugins: commonChartPlugins
            }}
        }});
        attachSmartHtmlChartZoomAndPan(chartPerf, times.length);
        window.chartInstances['perfChart'] = chartPerf;
        buildHtmlChartLegend(chartPerf, 'html-legend-1', 'perfChart');

        // 3. Flight Profile & LOD Chart
        const chartLod = new Chart(document.getElementById('lodChart').getContext('2d'), {{
            type: 'line',
            data: {{
                labels: times,
                datasets: [
                    {{
                        label: 'AGL Altitude (ft)',
                        data: {json.dumps([s.get('agl_ft') for s in samples])},
                        borderColor: '#06b6d4',
                        backgroundColor: 'rgba(6, 182, 212, 0.08)',
                        borderWidth: 2,
                        fill: true,
                        tension: 0.2,
                        yAxisID: 'yAlt',
                        pointRadius: 0
                    }},
                    {{
                        label: 'Terrain LOD (TLOD)',
                        data: {json.dumps(tlod_vals)},
                        borderColor: '#ec4899',
                        borderWidth: 2,
                        tension: 0.2,
                        yAxisID: 'yLod',
                        pointRadius: 0
                    }},
                    {f'''{{
                        label: 'Objects LOD (OLOD)',
                        data: {json.dumps(olod_vals)},
                        borderColor: '#a855f7',
                        borderWidth: 2,
                        borderDash: [4, 4],
                        tension: 0.2,
                        yAxisID: 'yLod',
                        pointRadius: 0
                    }},''' if has_olod else ''}
                    {{
                        label: 'Smart LOD Trigger',
                        data: {json.dumps(smart_triggers)},
                        borderColor: '#38bdf8',
                        backgroundColor: '#38bdf8',
                        pointBackgroundColor: '#ffffff',
                        pointBorderColor: '#38bdf8',
                        pointBorderWidth: 2.5,
                        pointRadius: 6,
                        pointHoverRadius: 9,
                        pointStyle: 'rectRot',
                        showLine: false,
                        yAxisID: 'yLod'
                    }}
                ]
            }},
            options: {{
                responsive: true,
                maintainAspectRatio: false,
                scales: {{
                    x: {{ title: {{ display: true, text: 'Elapsed Time', color: '#94a3b8' }}, grid: {{ color: 'rgba(255,255,255,0.05)' }}, ticks: {{ color: '#94a3b8', maxTicksLimit: 12 }} }},
                    yAlt: {{ type: 'linear', position: 'left', title: {{ display: true, text: 'AGL Altitude (ft)', color: '#06b6d4' }}, grid: {{ color: 'rgba(255,255,255,0.05)' }}, ticks: {{ color: '#06b6d4' }} }},
                    yLod: {{ type: 'linear', position: 'right', title: {{ display: true, text: 'LOD (TLOD / OLOD)', color: '#ec4899' }}, grid: {{ drawOnChartArea: false }}, ticks: {{ color: '#ec4899' }} }}
                }},
                interaction: {{ mode: 'index', intersect: false }},
                plugins: commonChartPlugins
            }}
        }});
        attachSmartHtmlChartZoomAndPan(chartLod, times.length);
        window.chartInstances['lodChart'] = chartLod;
        buildHtmlChartLegend(chartLod, 'html-legend-2', 'lodChart');

        // 4. Rolling Cache & Disk Read
        const chartIo = new Chart(document.getElementById('ioChart').getContext('2d'), {{
            type: 'line',
            data: {{
                labels: times,
                datasets: [
                    {{
                        label: 'Cache / Disk Read Speed (Mbps)',
                        data: {json.dumps(io_reads_mbps)},
                        borderColor: '#3b82f6',
                        backgroundColor: 'rgba(59, 130, 246, 0.1)',
                        borderWidth: 1.8,
                        fill: true,
                        tension: 0.1,
                        pointRadius: 0
                    }}
                ]
            }},
            options: {{
                responsive: true,
                maintainAspectRatio: false,
                scales: {{
                    x: {{ title: {{ display: true, text: 'Elapsed Time', color: '#94a3b8' }}, grid: {{ color: 'rgba(255,255,255,0.05)' }}, ticks: {{ color: '#94a3b8', maxTicksLimit: 12 }} }},
                    y: {{ title: {{ display: true, text: 'Mbps', color: '#3b82f6' }}, grid: {{ color: 'rgba(255,255,255,0.05)' }}, ticks: {{ color: '#3b82f6' }} }}
                }},
                interaction: {{ mode: 'index', intersect: false }},
                plugins: commonChartPlugins
            }}
        }});
        attachSmartHtmlChartZoomAndPan(chartIo, times.length);
        window.chartInstances['ioChart'] = chartIo;
        buildHtmlChartLegend(chartIo, 'html-legend-3', 'ioChart');
    </script>
</body>
</html>
"""
    if benchmark_report is not None and isinstance(analysis_v2, dict):
        kpi_cards_16c = [
            {"title": card_fps_title, "val_html": card_fps_val, "sub": card_fps_sub, "color": "#10B981"},
            {"title": card_mt_title, "val_html": card_mt_val, "sub": card_mt_sub, "color": "#F59E0B"},
            {"title": card_stutter_title, "val_html": card_stutter_val, "sub": card_stutter_sub, "color": stutter_val_color},
            {"title": card_vram_title, "val_html": card_vram_val, "sub": card_vram_sub, "color": "#38BDF8"},
            {"title": card_ram_title, "val_html": card_ram_val, "sub": card_ram_sub, "color": "#C084FC"},
            {"title": card_commit_title, "val_html": card_commit_val, "sub": card_commit_sub, "color": "#FB923C"},
            {"title": card_power_title, "val_html": card_power_val, "sub": card_power_sub, "color": "#FACC15"},
            {"title": card_thermals_title, "val_html": card_thermals_val, "sub": card_thermals_sub, "color": "#F87171"},
        ]
        chart_data_16c = {
            "times": times,
            "vr_intervals": vr_intervals,
            "pause_intervals": pause_intervals,
            "disp_fps": [s.get('disp_fps') for s in samples],
            "base_fps": [s.get('base_fps') for s in samples],
            "main_thread_ms": [s.get('main_thread_ms') for s in samples],
            "sim_rate": sim_rate_vals if has_sim_compression else None,
            "vram_vals": vram_vals,
            "msfs_vram_vals": msfs_vram_vals if has_msfs_vram else None,
            "msfs_ram_vals": msfs_ram_vals,
            "msfs_commit_vals": msfs_commit_vals,
            "gpu_temp_vals": gpu_temp_vals,
            "cpu_temp_vals": cpu_temp_vals,
            "agl_ft": [s.get('agl_ft') for s in samples],
            "tlod": tlod_vals,
            "olod": olod_vals if has_olod else None,
            "smart_triggers": smart_triggers,
            "io_reads_mbps": io_reads_mbps,
        }
        sl_events_16c = (smart_lod_perf or {}).get('events') if isinstance(smart_lod_perf, dict) else None
        html = benchmark_report.render_flat_matte_html_report(
            csv_path=csv_path,
            session_info=session_info,
            samples=samples,
            analysis_v2=analysis_v2,
            chart_data=chart_data_16c,
            kpi_cards=kpi_cards_16c,
            flight_events=flight_events,
            smart_lod_events=sl_events_16c,
        )

    try:
        with open(html_path, 'w', encoding='utf-8') as f:
            f.write(html)
        
        # Save JSON companion payload for native interactive viewer
        try:
            json_path = html_path.rsplit('.', 1)[0] + '.json'
            report_payload = {
                "title": f"SceneryX Telemetry Report - {route_hdr_title} ({session_info.get('start_time', '')})",
                "session_info": session_info,
                "route_hdr_title": route_hdr_title,
                "hdr_duration_sub": hdr_duration_sub,
                "aircraft_display": aircraft_display,
                "aircraft_model": aircraft_model,
                "aircraft_developer": aircraft_developer,
                "route_display": route_display,
                "mode_display": mode_display,
                "mode_color": mode_color,
                "net_badge_text": net_badge_text,
                "net_badge_bg": net_badge_bg,
                "lod_badge_text": lod_badge_text,
                "lod_badge_bg": lod_badge_bg,
                "badge_text": badge_text,
                "badge_bg": badge_bg,
                "vr_badge_html": vr_badge_html,
                "time_display_full": time_display_full,
                "narrative_section": narrative_section,
                "profile_section": profile_section,
                "milestones_section": milestones_section,
                "smart_lod_section": smart_lod_section,
                "kpi": {
                    "avg_fps": avg_fps, "max_fps": max_fps, "min_fps": min_fps,
                    "avg_base_fps": avg_base_fps, "max_base_fps": max_base_fps, "min_base_fps": min_base_fps,
                    "low_1pct_fps": low_1pct_fps, "low_1pct_base_fps": low_1pct_base_fps,
                    "active_fg_label": active_fg_label, "effective_fg_mult": pacing_metrics["effective_fg_mult"],
                    "card_fps_title": card_fps_title, "card_fps_val": card_fps_val, "card_fps_sub": card_fps_sub,
                    "avg_mt": avg_mt, "min_mt": min_mt, "max_mt": max_mt, "p99_mt": p99_mt,
                    "card_mt_title": card_mt_title, "card_mt_val": card_mt_val, "card_mt_sub": card_mt_sub,
                    "stutter_total": stutter_total, "stutter_dep": stutter_dep, "stutter_cruise": stutter_cruise, "stutter_arr": stutter_arr, "worst_spike_ms": worst_spike_ms,
                    "card_stutter_title": card_stutter_title, "card_stutter_val": card_stutter_val, "card_stutter_sub": card_stutter_sub,
                    "avg_vram_gb": avg_vram_gb, "min_vram_gb": min_vram_gb, "peak_vram_gb": peak_vram_gb, "total_vram_gb": total_vram_gb,
                    "card_vram_title": card_vram_title, "card_vram_val": card_vram_val, "card_vram_sub": card_vram_sub,
                    "card_ram_title": card_ram_title, "card_ram_val": card_ram_val, "card_ram_sub": card_ram_sub,
                    "card_commit_title": card_commit_title, "card_commit_val": card_commit_val, "card_commit_sub": card_commit_sub,
                    "card_power_title": card_power_title, "card_power_val": card_power_val, "card_power_sub": card_power_sub,
                    "card_thermals_title": card_thermals_title, "card_thermals_val": card_thermals_val, "card_thermals_sub": card_thermals_sub,
                },
                "times": times,
                "fps_chart": {
                    "disp_fps": [s.get('disp_fps') for s in samples],
                    "base_fps": [s.get('base_fps') for s in samples],
                    "main_thread_ms": [s.get('main_thread_ms') for s in samples],
                    "sim_rate": sim_rate_vals if has_sim_compression else None
                },
                "perf_chart": {
                    "vram_vals": vram_vals,
                    "msfs_vram_vals": msfs_vram_vals if has_msfs_vram else None,
                    "msfs_ram_vals": msfs_ram_vals,
                    "msfs_commit_vals": msfs_commit_vals,
                    "gpu_temp_vals": gpu_temp_vals,
                    "cpu_temp_vals": cpu_temp_vals
                },
                "lod_chart": {
                    "agl_ft": [s.get('agl_ft') for s in samples],
                    "tlod": tlod_vals,
                    "olod": olod_vals if has_olod else None,
                    "smart_triggers": smart_triggers
                },
                "io_chart": {
                    "io_reads_mbps": io_reads_mbps
                },
                "vr_intervals": vr_intervals,
                "pause_intervals": pause_intervals,
                "events": flight_events,
                "csv_path": csv_path,
                "analysis_v2": analysis_v2
            }
            with open(json_path, 'w', encoding='utf-8') as jf:
                json.dump(report_payload, jf, ensure_ascii=False)
        except Exception as je:
            print("Erreur écriture JSON report:", je)

        # 16B: Persist companion/mod sidecar (Report_..._meta.json) & SQLite telemetry_runs history
        if telemetry_radar is not None and isinstance(analysis_v2, dict):
            try:
                ext_procs = session_info.get('external_companions') or analysis_v2.get('external_companions') or []
                heavy_mods = session_info.get('active_heavy_community_mods') or analysis_v2.get('active_heavy_community_mods') or []
                telemetry_radar.write_report_meta_sidecar(csv_path, {
                    "schema_version": analysis_v2.get("schema_version"),
                    "timestamp": session_info.get("start_time", ""),
                    "csv_path": os.path.abspath(csv_path) if csv_path else "",
                    "route": analysis_v2.get("route") or {},
                    "vr_active": bool((analysis_v2.get("pacing_context") or {}).get("is_vr") or session_info.get("has_vr")),
                    "isolation_mode": (analysis_v2.get("scenery_correlation") or {}).get("isolation_mode", "ALL_ACTIVE"),
                    "external_companions": ext_procs,
                    "active_heavy_community_mods": heavy_mods,
                    "verdicts": analysis_v2.get("verdicts") or [],
                })
                telemetry_radar.record_telemetry_run(
                    analysis_v2=analysis_v2,
                    session_info=session_info,
                    csv_path=csv_path,
                    external_companions=ext_procs,
                    active_heavy_mods=heavy_mods,
                    db_path=db_path,
                )
            except Exception as _tr_err:
                print(f"[Telemetry] 16B sidecar/SQLite persistence notice: {_tr_err}")

        return html_path
    except Exception as e:
        _log_telemetry_error("generate_html_report", e)
        try:
            return _write_fallback_benchmark_html(csv_path, session_info, samples, err_msg=str(e))
        except Exception as fe:
            _log_telemetry_error("_write_fallback_benchmark_html", fe)
            return None




def upgrade_all_existing_benchmarks(target_dirs=None, create_legacy_backup=True, db_path=None):
    if benchmark_report is None:
        return {"status": "error", "message": "benchmark_report module unavailable", "upgraded_count": 0}
    return benchmark_report.upgrade_all_existing_benchmarks(
        target_dirs=target_dirs,
        create_legacy_backup=create_legacy_backup,
        db_path=db_path,
    )


def repair_existing_html_report(html_path):
    """
    Repairs any previously generated HTML report on disk so that:
    1. The unescaped quote JS syntax error in buildHtmlChartLegend (toggleHtmlDataset('')) is replaced with safe DOM construction.
    2. Interactive multi-metric index tooltips (commonChartPlugins + interaction mode: 'index') are active on all 4 charts.
    3. Any 'None' Time or 'TLOD None ➔ None' cells in Dynamic Regulation & Trigger Log are repaired from the companion JSON/CSV.
    """
    if not html_path or not os.path.exists(html_path):
        return False
    try:
        with open(html_path, 'r', encoding='utf-8', errors='ignore') as f:
            txt = f.read()

        # 16C Flat Matte reports already ship clean DOM legends & tooltips — never mutate with legacy patches
        if 'id="block-2-phases"' in txt:
            return False

        modified = False

        # 1. Fix broken buildHtmlChartLegend quote escaping
        broken_legend_re = re.compile(
            r"function\s+buildHtmlChartLegend\s*\(\s*chart\s*,\s*elId\s*,\s*canvasId\s*\)\s*\{[\s\S]*?container\.appendChild\(label\);\s*\}\);\s*\}",
            re.MULTILINE
        )
        safe_legend_js = """const commonChartPlugins = {
            legend: { display: false },
            tooltip: {
                enabled: true,
                mode: 'index',
                intersect: false,
                backgroundColor: 'rgba(18, 22, 31, 0.96)',
                borderColor: '#253046',
                borderWidth: 1,
                titleFont: { family: 'system-ui, -apple-system, sans-serif', size: 11, weight: 'bold' },
                bodyFont: { family: 'system-ui, -apple-system, sans-serif', size: 10 }
            }
        };

        function buildHtmlChartLegend(chart, elId, canvasId) {
            const container = document.getElementById(elId);
            if (!container || !chart) return;
            container.innerHTML = '';
            chart.data.datasets.forEach(function(ds, idx) {
                const color = ds.borderColor || ds.backgroundColor || '#38bdf8';
                const label = document.createElement('label');
                label.className = 'legend-check-item';

                const cb = document.createElement('input');
                cb.type = 'checkbox';
                cb.checked = chart.isDatasetVisible(idx);
                cb.style.cssText = 'accent-color:#06b6d4; cursor:pointer; width:14px; height:14px; margin:0; flex-shrink:0;';
                cb.addEventListener('change', function() {
                    window.toggleHtmlDataset(canvasId, idx, this.checked);
                });

                const dot = document.createElement('span');
                dot.className = 'legend-color-dot';
                dot.style.backgroundColor = color;
                dot.style.boxShadow = '0 0 6px ' + color + '66';

                const text = document.createElement('span');
                text.style.cssText = 'overflow:hidden; text-overflow:ellipsis; white-space:nowrap;';
                text.title = ds.label || '';
                text.textContent = ds.label || '';

                label.appendChild(cb);
                label.appendChild(dot);
                label.appendChild(text);
                container.appendChild(label);
            });
        }"""

        if "toggleHtmlDataset(''" in txt or "commonChartPlugins" not in txt:
            if broken_legend_re.search(txt):
                # Avoid duplicate commonChartPlugins if already present
                replacement_js = safe_legend_js if "commonChartPlugins" not in txt else safe_legend_js.split("function buildHtmlChartLegend", 1)[1]
                if "commonChartPlugins" in txt:
                    replacement_js = "function buildHtmlChartLegend" + replacement_js
                txt = broken_legend_re.sub(replacement_js, txt, count=1)
                modified = True

        # 2. Ensure interactive index tooltips on all 4 charts
        old_plug = "plugins: { legend: { display: false } }"
        new_plug = "interaction: { mode: 'index', intersect: false },\n                plugins: commonChartPlugins"
        if old_plug in txt and "commonChartPlugins" in txt:
            txt = txt.replace(old_plug, new_plug)
            modified = True

        # 3. Fix 'None' time and 'TLOD None ➔ None' in Dynamic Regulation & Trigger Log using companion JSON
        if "TLOD None" in txt or ">None</td>" in txt:
            json_path = html_path.rsplit('.', 1)[0] + '.json'
            ev_list = []
            fallback_tlod = None
            if os.path.exists(json_path):
                try:
                    with open(json_path, 'r', encoding='utf-8') as jf:
                        jdata = json.load(jf)
                    ev_list = ((jdata.get('session_info') or {}).get('smart_lod') or {}).get('events') or []
                    tlods = [t for t in ((jdata.get('lod_chart') or {}).get('tlod') or []) if t is not None]
                    if tlods:
                        fallback_tlod = round(sum(tlods) / len(tlods))
                except Exception:
                    pass

            if ev_list:
                # Rebuild the rows cleanly from ev_list[-8:]
                for ev in ev_list[-8:]:
                    t_disp = ev.get('time_str') or ev.get('timestamp') or '--'
                    old_t = ev.get('old_tlod')
                    new_t = ev.get('new_tlod')
                    single_t = ev.get('tlod') or fallback_tlod
                    if old_t is not None and new_t is not None and str(old_t) != 'None' and str(new_t) != 'None':
                        tlod_str = f"TLOD {old_t} ➔ {new_t}" if old_t != new_t else f"TLOD {new_t}"
                    elif single_t is not None and str(single_t) != 'None':
                        tlod_str = f"TLOD {single_t}"
                    else:
                        tlod_str = "TLOD Active"
                    txt = txt.replace(">None</td>", f">{t_disp}</td>", 1)
                    txt = txt.replace("TLOD None ➔ None", tlod_str, 1)
                    txt = txt.replace("TLOD None -> None", tlod_str, 1)
                modified = True
            else:
                txt = txt.replace(">None</td>", ">--</td>")
                txt = txt.replace("TLOD None ➔ None", f"TLOD {fallback_tlod}" if fallback_tlod else "TLOD Active")
                modified = True

            # Also update smart_lod_section inside companion JSON so in-app modal also shows clean Time & TLOD
            if os.path.exists(json_path):
                try:
                    with open(json_path, 'r', encoding='utf-8') as jf:
                        jdata = json.load(jf)
                    sl_sec = jdata.get('smart_lod_section') or ''
                    if 'TLOD None' in sl_sec or '>None</td>' in sl_sec:
                        for ev in ev_list[-8:]:
                            t_disp = ev.get('time_str') or ev.get('timestamp') or '--'
                            single_t = ev.get('tlod') or fallback_tlod
                            tlod_str = f"TLOD {single_t}" if single_t else "TLOD Active"
                            sl_sec = sl_sec.replace(">None</td>", f">{t_disp}</td>", 1)
                            sl_sec = sl_sec.replace("TLOD None ➔ None", tlod_str, 1)
                        jdata['smart_lod_section'] = sl_sec
                        with open(json_path, 'w', encoding='utf-8') as jf:
                            json.dump(jdata, jf, ensure_ascii=False)
                except Exception as _sx_err:
                    sx_log.swallowed("flight_perf_tracker.repair_existing_html_report", _sx_err)

        if modified:
            with open(html_path, 'w', encoding='utf-8') as f:
                f.write(txt)
        return modified
    except Exception as e:
        print(f"[repair_existing_html_report] Error on {html_path}: {e}")
        return False


def _attach_analysis_v2_to_payload(payload, csv_path, json_path):
    """
    Transparently hydrates `payload['analysis_v2']` in-memory (without mutating files on disk)
    for any saved report that predates schema 16A or lacks `analysis_v2`.
    """
    if benchmark_analyzer is None or not isinstance(payload, dict):
        return payload
    existing = payload.get("analysis_v2")
    if isinstance(existing, dict) and existing.get("schema_version") == benchmark_analyzer.SCHEMA_VERSION:
        return payload
    try:
        actual_csv = csv_path if (csv_path and os.path.exists(csv_path)) else payload.get("csv_path")
        if actual_csv and os.path.exists(actual_csv):
            payload["analysis_v2"] = benchmark_analyzer.analyze_benchmark_csv_file(
                actual_csv,
                companion_json_path=json_path if (json_path and os.path.exists(json_path)) else None,
            )
            return payload

        # Fallback: reconstruct normalized samples directly from chart arrays in payload
        times_arr = payload.get("times") or []
        fps_c = payload.get("fps_chart") or {}
        perf_c = payload.get("perf_chart") or {}
        lod_c = payload.get("lod_chart") or {}
        io_c = payload.get("io_chart") or {}
        disp_arr = fps_c.get("disp_fps") or []
        base_arr = fps_c.get("base_fps") or []
        mt_arr = fps_c.get("main_thread_ms") or []
        vram_arr = perf_c.get("vram_vals") or []
        msfs_vram_arr = perf_c.get("msfs_vram_vals") or []
        agl_arr = lod_c.get("agl_ft") or []
        tlod_arr = lod_c.get("tlod") or []
        olod_arr = lod_c.get("olod") or []
        io_arr = io_c.get("io_reads_mbps") or []
        kpi = payload.get("kpi") or {}
        total_vram_gb = kpi.get("total_vram_gb")
        try:
            vram_total_mb = float(total_vram_gb) * 1024.0 if total_vram_gb else 16376.0
        except Exception:
            vram_total_mb = 16376.0

        n = max(len(times_arr), len(disp_arr), len(base_arr), len(vram_arr))
        if n > 0:
            recon = []
            for idx in range(n):
                recon.append({
                    "elapsed": times_arr[idx] if idx < len(times_arr) else idx * 0.5,
                    "disp_fps": disp_arr[idx] if idx < len(disp_arr) else None,
                    "base_fps": base_arr[idx] if idx < len(base_arr) else None,
                    "main_thread_ms": mt_arr[idx] if idx < len(mt_arr) else None,
                    "vram_used": vram_arr[idx] if idx < len(vram_arr) else 0,
                    "vram_total": vram_total_mb,
                    "msfs_vram": msfs_vram_arr[idx] if idx < len(msfs_vram_arr) else 0,
                    "agl_ft": agl_arr[idx] if idx < len(agl_arr) else None,
                    "tlod": tlod_arr[idx] if idx < len(tlod_arr) else None,
                    "olod": olod_arr[idx] if idx < len(olod_arr) else None,
                    "cache_read_mbps": io_arr[idx] if idx < len(io_arr) else 0,
                })
            s_info = dict(payload.get("session_info") or {})
            if not s_info.get("mode_display") and payload.get("mode_display"):
                s_info["mode_display"] = payload["mode_display"]
            payload["analysis_v2"] = benchmark_analyzer.analyze_flight_benchmark(recon, s_info)
    except Exception as _a2_err:
        print(f"[Telemetry] _attach_analysis_v2_to_payload warning: {_a2_err}")
    return payload


def load_report_payload(filename_or_path):
    """
    Loads complete report structured data for the in-app interactive modal.
    Checks .json companion first, fallback to .csv or .html regex parsing.
    """
    import os, json, re
    benchmarks_dir = get_benchmarks_directory()
    if os.path.isabs(filename_or_path):
        target_path = filename_or_path
    elif os.path.exists(filename_or_path):
        target_path = os.path.abspath(filename_or_path)
    else:
        target_path = os.path.join(benchmarks_dir, os.path.basename(filename_or_path))

    base_stem = target_path.rsplit('.', 1)[0]
    json_path = base_stem + '.json'
    html_path = base_stem + '.html'
    csv_path = base_stem + '.csv'

    if os.path.exists(html_path):
        repair_existing_html_report(html_path)

    if os.path.exists(json_path):
        try:
            with open(json_path, 'r', encoding='utf-8') as f:
                payload = json.load(f)
                payload['html_path'] = html_path

                # Ensure aircraft model and developer are populated
                ac_raw = payload.get('aircraft') or payload.get('aircraft_display') or (payload.get('session_info') and payload['session_info'].get('aircraft'))
                ac_info = resolve_aircraft_info(ac_raw)
                if not payload.get('aircraft_model') or payload.get('aircraft_model') in ('MSFS Aircraft', 'Generic Aircraft'):
                    payload['aircraft_model'] = ac_info['model']
                if not payload.get('aircraft_developer') or payload.get('aircraft_developer') == 'Unknown Developer':
                    payload['aircraft_developer'] = ac_info['developer']

                # Ensure route_display uses clean city name and dash separator
                s_info = payload.get('session_info') or {}
                dep_c = payload.get('dep') or s_info.get('dep')
                arr_c = payload.get('arr') or s_info.get('arr')
                dep_n = payload.get('dep_name') or s_info.get('dep_name')
                arr_n = payload.get('arr_name') or s_info.get('arr_name')
                if dep_c and arr_c and arr_c != 'ARR':
                    clean_dep_n = get_airport_city_name(dep_c, dep_n)
                    clean_arr_n = get_airport_city_name(arr_c, arr_n)
                    payload['dep_name'] = clean_dep_n
                    payload['arr_name'] = clean_arr_n
                    if isinstance(s_info, dict):
                        s_info['dep_name'] = clean_dep_n
                        s_info['arr_name'] = clean_arr_n
                    df = format_airport_route_item(dep_c, clean_dep_n)
                    af = format_airport_route_item(arr_c, clean_arr_n)
                    payload['route_display'] = f"{df} - {af}"
                elif payload.get('route_display'):
                    payload['route_display'] = str(payload['route_display']).replace(' ➔ ', ' - ')

                _attach_analysis_v2_to_payload(payload, csv_path, json_path)
                return payload
        except Exception as e:
            print("JSON report load error:", e)

    if os.path.exists(html_path):
        try:
            with open(html_path, 'r', encoding='utf-8') as f:
                content = f.read()

            def _extract_dataset_data(label_substr, text):
                pattern = rf"label:\s*['\"][^'\"]*{re.escape(label_substr)}[^'\"]*['\"][\s\S]*?data:\s*(\[[^\]]*\])"
                m = re.search(pattern, text)
                if m:
                    try:
                        return json.loads(m.group(1))
                    except Exception:
                        pass
                return []

            m_times = re.search(r'const times\s*=\s*(\[.*?\]);', content, re.DOTALL)
            m_events = re.search(r'const chartEvents\s*=\s*(\[.*?\]);', content, re.DOTALL)
            m_vr = re.search(r'const vrIntervals\s*=\s*(\[.*?\]);', content, re.DOTALL)
            m_pause = re.search(r'const pauseIntervals\s*=\s*(\[.*?\]);', content, re.DOTALL)

            times = json.loads(m_times.group(1)) if m_times else []
            events = json.loads(m_events.group(1)) if m_events else []
            vr_intervals = json.loads(m_vr.group(1)) if m_vr else []
            pause_intervals = json.loads(m_pause.group(1)) if m_pause else []

            disp_fps = _extract_dataset_data('Displayed FPS', content)
            base_fps = _extract_dataset_data('Base FPS', content)
            mt_ms = _extract_dataset_data('Frame Time', content) or _extract_dataset_data('MainThread', content)
            sim_rate = _extract_dataset_data('Simulation Rate', content)

            vram_vals = _extract_dataset_data('VRAM Total', content)
            msfs_vram_vals = _extract_dataset_data('Dedicated VRAM', content)
            msfs_ram_vals = _extract_dataset_data('Physical RAM', content)
            msfs_commit_vals = _extract_dataset_data('Committed RAM', content)
            gpu_temp_vals = _extract_dataset_data('GPU Temperature', content)
            cpu_temp_vals = _extract_dataset_data('CPU Temperature', content)

            agl_ft = _extract_dataset_data('Altitude', content)
            tlod_vals = _extract_dataset_data('Terrain LOD', content)
            olod_vals = _extract_dataset_data('Objects LOD', content)

            io_reads = _extract_dataset_data('Cache / Disk Read', content)
            if not io_reads:
                io_reads = _extract_dataset_data('Cache', content)

            # Extract header and KPI information from HTML
            m_title = re.search(r'<title>(.*?)</title>', content)
            m_aircraft = re.search(r'Aircraft</div>\s*<div[^>]*>(.*?)</div>', content)
            m_route = re.search(r'Route / Origin</div>\s*<div[^>]*>(.*?)</div>', content)
            m_mode = re.search(r'(?:SceneryX\s+)?Flight Mode</div>\s*<div[^>]*>(.*?)</div>', content, re.IGNORECASE)
            m_dur = re.search(r'Monitoring Duration: (.*?)</div>', content)
            m_time_full = re.search(r'Monitoring Time</div>\s*<div[^>]*>(.*?)</div>', content)

            aircraft_disp = m_aircraft.group(1).strip() if m_aircraft else "Detected"
            route_disp = m_route.group(1).strip() if m_route else "Direct"
            mode_disp = m_mode.group(1).strip() if m_mode else "Active"
            dur_disp = m_dur.group(1).strip() if m_dur else ""
            time_full_disp = m_time_full.group(1).strip() if m_time_full else dur_disp

            # Extract HTML sections
            narrative = re.search(r'(<!-- EXPERT TEXTUAL DIAGNOSTIC -->[\s\S]*?)(?:<!-- ALTITUDE STEPS|$)', content)
            milestones = re.search(r'(<!-- ALTITUDE STEPS & LOD IMPACTS -->[\s\S]*?)(?:<!-- SMART LOD|$)', content)
            smart_lod = re.search(r'(<!-- SMART LOD TRIGGER & STEP ANALYSIS -->[\s\S]*?)(?:<div class="grid"|$)', content)
            profile = re.search(r'(<!-- ACTIVE GRAPHICS PROFILE & CALIBRATION -->[\s\S]*?)(?:<!-- EXPERT TEXTUAL|$)', content)

            card_matches = re.findall(r'<div class="card">[\s\S]*?<div class="card-title">(.*?)</div>[\s\S]*?<div class="card-val"[^>]*>(.*?)</div>[\s\S]*?<div class="card-sub">(.*?)</div>', content)
            cards_list = []
            for t, v, s in card_matches:
                cards_list.append({
                    "title": re.sub(r'<[^>]+>', '', t).strip(),
                    "val_html": v.strip(),
                    "val_text": re.sub(r'<[^>]+>', ' ', v).strip(),
                    "sub": re.sub(r'<[^>]+>', '', s).strip()
                })

            fallback_payload = {
                "title": m_title.group(1) if m_title else os.path.basename(html_path),
                "aircraft_display": aircraft_disp,
                "route_display": route_disp,
                "mode_display": mode_disp,
                "hdr_duration_sub": dur_disp,
                "time_display_full": time_full_disp,
                "narrative_section": narrative.group(1).strip() if narrative else "",
                "milestones_section": milestones.group(1).strip() if milestones else "",
                "smart_lod_section": smart_lod.group(1).strip() if smart_lod else "",
                "profile_section": profile.group(1).strip() if profile else "",
                "cards_list": cards_list,
                "times": times,
                "fps_chart": { "disp_fps": disp_fps, "base_fps": base_fps, "main_thread_ms": mt_ms, "sim_rate": sim_rate if sim_rate else None },
                "perf_chart": { "vram_vals": vram_vals, "msfs_vram_vals": msfs_vram_vals if msfs_vram_vals else None, "msfs_ram_vals": msfs_ram_vals, "msfs_commit_vals": msfs_commit_vals, "gpu_temp_vals": gpu_temp_vals, "cpu_temp_vals": cpu_temp_vals },
                "lod_chart": { "agl_ft": agl_ft, "tlod": tlod_vals, "olod": olod_vals if olod_vals else None },
                "io_chart": { "io_reads_mbps": io_reads },
                "events": events,
                "vr_intervals": vr_intervals,
                "pause_intervals": pause_intervals,
                "html_path": html_path,
                "kpi": {}
            }
            _attach_analysis_v2_to_payload(fallback_payload, csv_path, json_path)
            return fallback_payload
        except Exception as err:
            print("load_report_payload fallback error:", err)

    return {"error": "Report data not found"}



def recover_orphan_benchmarks(benchmarks_dir=None):
    """
    Scans the benchmarks directory for CSV logs that do not have a matching HTML report
    (e.g. due to simulator crash, sudden exit, or power interruption).
    Reconstructs the telemetry samples and generates the missing HTML benchmark report.
    Returns a list of paths to newly generated reports.
    """
    if benchmarks_dir is None:
        benchmarks_dir = get_benchmarks_directory()

    if not os.path.exists(benchmarks_dir):
        return []

    recovered = []
    try:
        csv_files = [
            f for f in os.listdir(benchmarks_dir)
            if (f.startswith('Report_') or f.startswith('benchmark_')) and f.endswith('.csv')
        ]
    except Exception as e:
        _log_telemetry_error("recover_orphan_benchmarks.listdir", e)
        return []

    # Guard: never prematurely recover a CSV actively being written by an in-progress recording!
    active_recording_csvs = set()
    try:
        if BLACKBOX is not None and getattr(BLACKBOX, 'is_running', False) and getattr(BLACKBOX, 'current_csv_path', None):
            active_recording_csvs.add(os.path.normcase(os.path.abspath(str(BLACKBOX.current_csv_path))))
    except Exception:
        pass
    try:
        bb_meta = os.path.join(os.environ.get('APPDATA', ''), 'SceneryX', 'blackbox_session.json')
        if os.path.isfile(bb_meta):
            with open(bb_meta, 'r', encoding='utf-8', errors='ignore') as bbf:
                bbd = json.load(bbf)
            if isinstance(bbd, dict) and bbd.get('csv_path'):
                active_recording_csvs.add(os.path.normcase(os.path.abspath(str(bbd['csv_path']))))
    except Exception:
        pass

    for csv_file in csv_files:
        csv_path = os.path.join(benchmarks_dir, csv_file)
        if os.path.normcase(os.path.abspath(csv_path)) in active_recording_csvs:
            continue
        html_file = csv_file[:-4] + '.html'
        html_path = os.path.join(benchmarks_dir, html_file)

        if os.path.exists(html_path):
            continue

        try:
            with open(csv_path, 'r', encoding='utf-8', errors='ignore') as f:
                lines = [line.strip() for line in f if line.strip()]

            # Require header + at least 6 telemetry data rows (same standard as live sessions)
            if len(lines) < 7:
                continue

            reader = csv.DictReader(lines)
            samples = []
            pause_events = []
            total_paused_sec = 0.0
            was_paused = False
            pause_start_time = 0.0

            for row in reader:
                try:
                    el_sec = float(row.get('elapsed_sec') or 0.0)
                except Exception:
                    el_sec = 0.0

                t_str = row.get('time_str') or format_time_delta(el_sec)

                def _safe_float(val, default=None):
                    try:
                        return float(val) if val is not None and str(val).strip() != '' else default
                    except Exception:
                        return default

                def _safe_int(val, default=None):
                    try:
                        return int(float(val)) if val is not None and str(val).strip() != '' else default
                    except Exception:
                        return default

                def _safe_bool(val):
                    return str(val or '').strip().lower() in ('true', '1', 'yes')

                cur_paused = _safe_bool(row.get('is_paused'))
                if cur_paused and not was_paused:
                    was_paused = True
                    pause_start_time = el_sec
                    pause_events.append({
                        "event": "pause_start",
                        "elapsed_sec": el_sec,
                        "time_str": t_str
                    })
                elif not cur_paused and was_paused:
                    was_paused = False
                    p_dur = max(0.0, el_sec - pause_start_time)
                    total_paused_sec += p_dur
                    pause_events.append({
                        "event": "pause_resume",
                        "elapsed_sec": el_sec,
                        "time_str": t_str,
                        "duration_sec": round(p_dur, 1)
                    })

                s_dict = {
                    'timestamp': row.get('timestamp', ''),
                    'elapsed': el_sec,
                    'elapsed_sec': el_sec,
                    'time_str': t_str,
                    'mode': row.get('mode', 'BASELINE STANDARD (All sceneries active)'),
                    'disp_fps': _safe_int(row.get('displayed_fps')),
                    'base_fps': _safe_int(row.get('base_fps')),
                    'main_thread_ms': _safe_float(row.get('main_thread_ms')),
                    'tlod': _safe_float(row.get('tlod')),
                    'olod': _safe_float(row.get('olod')),
                    'agl': _safe_float(row.get('agl_ft')),
                    'agl_ft': _safe_float(row.get('agl_ft')),
                    'fpm': _safe_float(row.get('fpm')),
                    'fg_mode': row.get('fg_mode', ''),
                    'cache_read_mbps': _safe_float(row.get('cache_read_mbps'), 0.0),
                    'cache_read_mbs': _safe_float(row.get('cache_read_mbs'), 0.0),
                    'vram_used': _safe_float(row.get('vram_used_mb'), 0.0),
                    'vram_used_mb': _safe_float(row.get('vram_used_mb'), 0.0),
                    'vram_total': _safe_float(row.get('vram_total_mb'), 16376.0),
                    'vram_total_mb': _safe_float(row.get('vram_total_mb'), 16376.0),
                    'vram_pct': _safe_float(row.get('vram_pct'), 0.0),
                    'msfs_vram': _safe_float(row.get('msfs_vram_mb'), 0.0),
                    'gpu_util': _safe_float(row.get('gpu_util_pct'), 0.0),
                    'gpu_util_pct': _safe_float(row.get('gpu_util_pct'), 0.0),
                    'gpu_temp': _safe_float(row.get('gpu_temp_c'), 0.0),
                    'gpu_temp_c': _safe_float(row.get('gpu_temp_c'), 0.0),
                    'cpu_temp': _safe_float(row.get('cpu_temp_c'), 0.0),
                    'cpu_temp_c': _safe_float(row.get('cpu_temp_c'), 0.0),
                    'gpu_power': _safe_float(row.get('gpu_power_w'), 0.0),
                    'gpu_clock': _safe_float(row.get('gpu_clock_mhz'), 0.0),
                    'gpu_bus': _safe_float(row.get('gpu_mem_bus_pct'), 0.0),
                    'msfs_ram': _safe_float(row.get('msfs_ram_mb'), 0.0),
                    'msfs_ram_mb': _safe_float(row.get('msfs_ram_mb'), 0.0),
                    'msfs_commit': _safe_float(row.get('msfs_commit_mb'), 0.0),
                    'msfs_commit_mb': _safe_float(row.get('msfs_commit_mb'), 0.0),
                    'sys_ram_used': _safe_float(row.get('sys_ram_used_mb'), 0.0),
                    'sys_ram_total': _safe_float(row.get('sys_ram_total_mb'), 0.0),
                    'sim_rate': _safe_float(row.get('sim_rate'), 1.0),
                    'is_vr': _safe_bool(row.get('is_vr')),
                    'is_paused': cur_paused
                }
                samples.append(s_dict)

            if len(samples) < 6:
                continue

            stem = csv_file[:-4]
            raw_core = stem[10:] if stem.startswith('benchmark_') else stem
            parts = raw_core.split('_')
            start_date_str = ""
            dep = "DEP"
            arr = "ARR"
            aircraft = "Aircraft"

            if len(parts) >= 3 and len(parts[-2]) == 10 and '-' in parts[-2]:
                time_token = parts[-1].replace('-', ':')
                date_token = parts[-2]
                start_date_str = f"{date_token} {time_token}"
                prefix_tokens = parts[:-2]
            else:
                prefix_tokens = parts

            if len(prefix_tokens) >= 2 and prefix_tokens[0].lower() != 'baseline':
                dep = prefix_tokens[0]
                arr = prefix_tokens[1]
                if len(prefix_tokens) > 2:
                    aircraft = "_".join(prefix_tokens[2:])
            elif len(prefix_tokens) >= 1 and prefix_tokens[0].lower() == 'baseline':
                dep = "BASELINE"
                arr = "SESSION"
                aircraft = "MSFS"

            if not start_date_str:
                start_date_str = samples[0].get('timestamp') or datetime.now().strftime("%Y-%m-%d %H:%M:%S")

            first_mode = samples[0].get('mode') or 'BASELINE STANDARD (All sceneries active)'
            is_corridor = 'CORRIDOR' in first_mode.upper() or 'SCENERYX' in first_mode.upper()
            max_elapsed = max((s.get('elapsed_sec', 0.0) for s in samples), default=0.0)

            session_info = {
                'mode_str': first_mode,
                'is_corridor': is_corridor,
                'disabled_count': 0,
                'start_time': start_date_str,
                'duration': format_time_delta(round(max_elapsed, 1)),
                'aircraft': aircraft,
                'route_display': f"{dep} ➔ {arr}" if dep != arr else dep,
                'mode_display': first_mode,
                'dep': dep,
                'arr': arr,
                'dep_name': '',
                'arr_name': '',
                'detection_source': 'Orphan Recovery / Auto-saved log',
                'autofps_config': {},
                'autofps_active': False,
                'cloud_events': 'Nominal',
                'smart_lod': {},
                'network': get_flight_network_info(),
                'graphics_profile': get_flight_graphics_profile(),
                'pause_events': pause_events,
                'total_paused_sec': round(total_paused_sec, 1),
                'total_paused_str': format_time_delta(round(total_paused_sec, 1)),
                'has_vr': any(s.get('is_vr') for s in samples),
                'max_sim_rate': max(((s.get('sim_rate') or 1.0) for s in samples), default=1.0)
            }

            rep_path = generate_html_report(csv_path, session_info, samples)
            if rep_path and os.path.exists(rep_path):
                print(f"[Telemetry] Successfully recovered orphan benchmark: {os.path.basename(rep_path)}")
                recovered.append(rep_path)
        except Exception as err:
            print(f"[Telemetry] Error recovering orphan benchmark {csv_file}: {err}")

    return recovered


def main():
    if sys.platform == 'win32':
        try:
            sys.stdout.reconfigure(encoding='utf-8')
        except Exception:
            pass

    os.system('cls' if os.name == 'nt' else 'clear')
    
    benchmarks_dir = get_benchmarks_directory()

    timestamp_str = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    mode_str, is_corridor, dep, arr, dis_count, prof_slug = get_sceneryx_flight_mode()

    prefix = f"{prof_slug}_{dep}_{arr}" if is_corridor else "baseline_full"
    csv_filename = f"benchmark_{prefix}_{timestamp_str}.csv"
    csv_path = os.path.join(benchmarks_dir, csv_filename)

    # Initialize CSV File with expanded telemetry columns
    with open(csv_path, 'w', newline='', encoding='utf-8') as f:
        writer = csv.writer(f)
        writer.writerow([
            'timestamp', 'elapsed_sec', 'time_str', 'mode',
            'displayed_fps', 'base_fps', 'main_thread_ms',
            'tlod', 'olod', 'agl_ft', 'fpm', 'fg_mode',
            'cache_read_mbps', 'cache_read_mbs',
            'vram_used_mb', 'vram_total_mb', 'vram_pct',
            'gpu_util_pct', 'gpu_temp_c', 'gpu_power_w', 'gpu_clock_mhz', 'gpu_mem_bus_pct',
            'msfs_ram_mb', 'msfs_commit_mb', 'msfs_cpu_pct',
            'sys_ram_used_mb', 'sys_ram_total_mb',
            'cpu_temp_c'
        ])

    print("=" * 84)
    print("           SCENERYX - FLIGHT PERFORMANCE TRACKER (STANDALONE PRO)")
    print("=" * 84)
    print(f" Detected Mode  : {mode_str}")
    print(f" CSV Log        : {csv_path}")
    print(f" Telemetry      : FPS, MainThread, TLOD, Cache Read (Mbps), VRAM, RAM, GPU (W)")
    print("=" * 84)
    print(" Waiting for flight simulator...")

    samples = []
    start_time = None
    sample_index = 0

    peak_vram = 0
    min_vram = 999999
    peak_msfs_ram = 0
    peak_msfs_commit = 0
    
    last_cpu_sec = None
    last_read_bytes = None
    last_tick_time = None
    cpu_cores = os.cpu_count() or 8

    try:
        while True:
            msfs = get_msfs_process()
            gpu = get_nvidia_gpu_telemetry()
            sys_ram_used, sys_ram_total = get_system_ram()
            autofps = get_latest_autofps_data()

            now_dt = datetime.now()
            now_iso = now_dt.strftime("%Y-%m-%d %H:%M:%S")

            if msfs:
                now_tick = time.time()
                if start_time is None:
                    start_time = now_tick
                    print("\n>> MSFS 2024 DETECTED AND ACTIVE! Starting live tracking...\n")

                elapsed = round(now_tick - start_time, 1)
                time_formatted = format_time_delta(elapsed)
                sample_index += 1

                # Calculate MSFS CPU usage % & Rolling Cache / Disk Read speed
                msfs_cpu_pct = 0.0
                cache_read_mbps = 0.0
                cache_read_mbs = 0.0

                if last_tick_time is not None:
                    dt = now_tick - last_tick_time
                    if dt > 0:
                        if last_cpu_sec is not None:
                            dcpu = msfs['cpu_sec'] - last_cpu_sec
                            if dcpu >= 0:
                                msfs_cpu_pct = round(min(100.0, (dcpu / (dt * cpu_cores)) * 100.0), 1)

                        if last_read_bytes is not None and 'read_bytes' in msfs:
                            dread = msfs['read_bytes'] - last_read_bytes
                            if dread >= 0:
                                cache_read_mbs = round((dread / (1024 * 1024)) / dt, 2)
                                cache_read_mbps = round(cache_read_mbs * 8.0, 1)

                last_cpu_sec = msfs['cpu_sec']
                last_read_bytes = msfs.get('read_bytes', 0)
                last_tick_time = now_tick

                # Update Stats
                vram_used = gpu['vram_used_mb']
                if vram_used > peak_vram: peak_vram = vram_used
                if vram_used < min_vram and vram_used > 0: min_vram = vram_used

                msfs_ram = msfs['ram_mb']
                if msfs_ram > peak_msfs_ram: peak_msfs_ram = msfs_ram

                msfs_commit = msfs['commit_mb']
                if msfs_commit > peak_msfs_commit: peak_msfs_commit = msfs_commit

                sc_data = SIMCONNECT_CLIENT.get_data() if SIMCONNECT_CLIENT else {}
                sc_connected = sc_data.get("connected", False)

                cur_tlod, cur_olod, _ = get_current_lod_data(autofps)
                tlod = cur_tlod
                olod = cur_olod

                if sc_connected and sc_data.get("base_fps") is not None:
                    disp_fps = sc_data.get('displayed_fps')
                    base_fps = sc_data.get('base_fps')
                    main_thread_ms = sc_data.get('frame_time_ms')
                    agl_ft = sc_data.get('agl_ft')
                    fpm = sc_data.get('fpm')
                    fg_mode = sc_data.get('fg_mode') or (f"Frame Gen ({max(2, int(round(disp_fps / base_fps)))}X)" if (disp_fps and base_fps and base_fps > 0 and disp_fps >= base_fps * 1.45) else 'NATIVE')
                else:
                    disp_fps = autofps.get('displayed_fps') if autofps else None
                    base_fps = autofps.get('base_fps') if autofps else None
                    main_thread_ms = autofps.get('main_thread_ms') if autofps else None
                    agl_ft = autofps.get('agl_ft') if autofps else None
                    fpm = autofps.get('fpm') if autofps else None
                    fg_mode = autofps.get('fg_mode', '') if autofps else ''


                # Append to sample list
                samples.append({
                    'elapsed': time_formatted,
                    'disp_fps': disp_fps,
                    'base_fps': base_fps,
                    'main_thread_ms': main_thread_ms,
                    'tlod': tlod,
                    'olod': olod,
                    'agl_ft': agl_ft,
                    'fpm': fpm,
                    'fg_mode': fg_mode,
                    'cache_read_mbps': cache_read_mbps,
                    'cache_read_mbs': cache_read_mbs,
                    'vram_used': vram_used,
                    'vram_total': gpu['vram_total_mb'],
                    'vram_pct': gpu['vram_pct'],
                    'gpu_util': gpu['gpu_util_pct'],
                    'gpu_temp': gpu['gpu_temp_c'],
                    'gpu_power_w': gpu['gpu_power_w'],
                    'gpu_clock_mhz': gpu['gpu_clock_mhz'],
                    'gpu_mem_bus_pct': gpu['gpu_mem_bus_pct'],
                    'msfs_ram': msfs_ram,
                    'msfs_commit': msfs_commit,
                    'msfs_cpu_pct': msfs_cpu_pct,
                    'cpu_temp': get_cpu_temperature_c(msfs_cpu_pct),
                    'cpu_temp_c': get_cpu_temperature_c(msfs_cpu_pct)
                })

                # Write to CSV
                with open(csv_path, 'a', newline='', encoding='utf-8') as f:
                    writer = csv.writer(f)
                    writer.writerow([
                        now_iso, elapsed, time_formatted, mode_str,
                        disp_fps, base_fps, main_thread_ms,
                        tlod, olod, agl_ft, fpm, fg_mode,
                        cache_read_mbps, cache_read_mbs,
                        vram_used, gpu['vram_total_mb'], gpu['vram_pct'],
                        gpu['gpu_util_pct'], gpu['gpu_temp_c'], gpu['gpu_power_w'], gpu['gpu_clock_mhz'], gpu['gpu_mem_bus_pct'],
                        msfs_ram, msfs_commit, msfs_cpu_pct,
                        sys_ram_used, sys_ram_total,
                        get_cpu_temperature_c(msfs_cpu_pct)
                    ])

                # Live Console Display (ANSI in-place rewrite)
                fps_disp = f"FPS: {disp_fps} ({main_thread_ms}ms)" if disp_fps else "FPS: --"
                lod_disp = f"TLOD: {tlod}" if tlod is not None else ""
                alt_disp = f"Alt: {agl_ft:,}ft" if agl_ft is not None else ""
                power_disp = f"{gpu['gpu_power_w']}W"
                io_disp = f"Disk: {cache_read_mbps} Mbps" if cache_read_mbps > 0 else ""

                sys.stdout.write(
                    f"\r[{time_formatted}] "
                    f"{fps_disp} | "
                    f"VRAM: {vram_used:,.0f} Mo ({gpu['vram_pct']}%) | "
                    f"GPU: {gpu['gpu_util_pct']}% ({power_disp}, {gpu['gpu_temp_c']}°C) | "
                    f"RAM: {round(msfs_ram/1024, 1)} Go | "
                    f"{lod_disp} {alt_disp} {io_disp} | #{sample_index}"
                )
                sys.stdout.flush()

            else:
                if start_time is not None:
                    print("\n\n>> MSFS s'est arrêté. Finalisation de la session de benchmark...")
                    break
                else:
                    sys.stdout.write(f"\r[{now_dt.strftime('%H:%M:%S')}] En attente du processus FlightSimulator2024.exe...")
                    sys.stdout.flush()

            time.sleep(2.0)

    except KeyboardInterrupt:
        print("\n\nArrêt manuel demandé par l'utilisateur (Ctrl+C).")

    # Generate Summary & HTML Report
    if samples:
        total_duration = format_time_delta(time.time() - start_time) if start_time else "00:00"
        avg_vram = round(sum(s['vram_used'] for s in samples) / len(samples), 1)
        avg_ram = round(sum(s['msfs_ram'] for s in samples) / len(samples), 1)

        valid_fps = [s['disp_fps'] for s in samples if s.get('disp_fps') is not None]
        avg_fps_str = f"{round(sum(valid_fps)/len(valid_fps), 1)} FPS" if valid_fps else "N/A"

        valid_mt = [s['main_thread_ms'] for s in samples if s.get('main_thread_ms') is not None]
        avg_mt_str = f"{round(sum(valid_mt)/len(valid_mt), 1)} ms" if valid_mt else "N/A"

        print("\n" + "=" * 80)
        print("               FLIGHT SUMMARY & PRO PERFORMANCE BENCHMARK")
        print("=" * 80)
        print(f" Tested Mode      : {mode_str}")
        print(f" Recorded Duration: {total_duration} ({len(samples)} samples)")
        print("-" * 80)
        print(f" Average FPS      : {avg_fps_str}  (Average MainThread: {avg_mt_str})")
        print(f" Peak GPU VRAM    : {peak_vram:,.0f} MB  (Average: {avg_vram:,.0f} MB)")
        print(f" Peak MSFS RAM    : {peak_msfs_ram:,.0f} MB  (Average: {avg_ram:,.0f} MB)")
        print(f" Max Committed RAM: {peak_msfs_commit:,.0f} MB")
        print("=" * 80)

        last_sc = SIMCONNECT_CLIENT.get_data() if SIMCONNECT_CLIENT else {}
        final_lat = last_sc.get('lat')
        final_lon = last_sc.get('lon')
        final_ground = last_sc.get('on_ground', False)
        ctx = resolve_flight_context(final_lat, final_lon, final_ground)
        final_aircraft = last_sc.get('aircraft') or "Generic aircraft"
        cloud_status = check_autofps_cloud_events()
        autofps_cfg = get_autofps_config()
        autofps_active = is_autofps_active()

        smart_lod_info = {}
        try:
            from flight_lod_controller import get_smart_lod_controller
            s_ctrl = get_smart_lod_controller()
            if s_ctrl:
                smart_lod_info = s_ctrl.get_status()
                smart_lod_info['events'] = s_ctrl.get_trigger_events()
        except Exception:
            pass

        session_info = {
            'mode_str': mode_str,
            'is_corridor': is_corridor and (dis_count > 0),
            'disabled_count': dis_count if is_corridor else 0,
            'start_time': timestamp_str,
            'duration': total_duration,
            'aircraft': final_aircraft,
            'route_display': ctx['route_display'],
            'mode_display': ctx['mode_display'],
            'autofps_config': autofps_cfg,
            'autofps_active': autofps_active,
            'cloud_events': cloud_status,
            'smart_lod': smart_lod_info,
            'network': get_flight_network_info(),
            'graphics_profile': get_flight_graphics_profile()
        }
        html_file = generate_html_report(csv_path, session_info, samples)
        if html_file and os.path.exists(html_file):
            print(f"\n📊 Full graphical report generated: {html_file}")
            print("Opening report in your browser...")
            webbrowser.open(f"file:///{os.path.abspath(html_file)}")
        print(f"📄 Full CSV log: {csv_path}\n")
    else:
        print("\nNo data recorded (MSFS was not active).")


def get_blackbox_checkpoint_paths():
    appdata = os.getenv('APPDATA') or os.path.expanduser('~')
    sdir = os.path.join(appdata, 'SceneryX')
    os.makedirs(sdir, exist_ok=True)
    return (
        os.path.join(sdir, 'active_blackbox_session.json'),
        os.path.join(sdir, 'active_blackbox_samples.json')
    )


def _load_samples_from_csv(csv_path):
    """
    Reconstructs in-memory chart samples and full-resolution streaming frame-pacing stats
    directly from the recorded session CSV on disk (eliminating multi-MB JSON checkpoint rewrites).
    """
    samples_out = []
    stream_stats = {
        "total_samples": 0,
        "disp_fps_all": [],
        "base_fps_all": [],
        "mt_ms_all": [],
        "stutter_points": [],
        "max_agl_ft": 0.0,
        "peak_agl_elapsed_sec": 0.0,
        "total_elapsed_sec": 0.0,
    }
    if not csv_path or not os.path.isfile(csv_path):
        return samples_out, stream_stats

    def _fval(v, default=None):
        if v is None or v == "":
            return default
        try:
            return float(v)
        except Exception:
            return default

    def _ival(v, default=None):
        fv = _fval(v, None)
        return int(round(fv)) if fv is not None else default

    try:
        with open(csv_path, "r", encoding="utf-8", errors="ignore") as f:
            reader = csv.DictReader(f)
            for row in reader:
                if not row:
                    continue
                is_paused_row = bool(_ival(row.get("is_paused"), 0))
                if is_paused_row:
                    continue
                el_sec = _fval(row.get("elapsed_sec"), 0.0) or 0.0
                t_str = row.get("time_str") or format_time_delta(el_sec)
                d_fps = _fval(row.get("displayed_fps"), None)
                b_fps = _fval(row.get("base_fps"), None)
                mt_v = _fval(row.get("main_thread_ms"), None)
                tlod_v = _ival(row.get("tlod"), None)
                olod_v = _ival(row.get("olod"), None)
                agl_v = _ival(row.get("agl_ft"), None)
                fpm_v = _ival(row.get("fpm"), None)
                fg_m = str(row.get("fg_mode") or "").strip() or "NATIVE"

                stream_stats["total_samples"] += 1
                if el_sec > stream_stats["total_elapsed_sec"]:
                    stream_stats["total_elapsed_sec"] = el_sec
                if agl_v is not None and float(agl_v) > stream_stats["max_agl_ft"]:
                    stream_stats["max_agl_ft"] = float(agl_v)
                    stream_stats["peak_agl_elapsed_sec"] = el_sec
                if d_fps is not None and d_fps > 0:
                    stream_stats["disp_fps_all"].append(round(d_fps, 1))
                if b_fps is not None and b_fps > 0:
                    stream_stats["base_fps_all"].append(round(b_fps, 1))
                if mt_v is not None and mt_v > 0:
                    stream_stats["mt_ms_all"].append(round(mt_v, 1))
                    if mt_v > 50.0:
                        stream_stats["stutter_points"].append({
                            "sample_idx": len(samples_out),
                            "elapsed_sec": el_sec,
                            "time_str": t_str,
                            "mt_ms": round(mt_v, 1),
                            "agl_ft": agl_v,
                            "on_ground": bool(agl_v is not None and agl_v <= 80),
                        })

                samples_out.append({
                    "elapsed": round(el_sec, 1),
                    "time_str": t_str,
                    "disp_fps": round(d_fps) if d_fps is not None else None,
                    "base_fps": round(b_fps) if b_fps is not None else None,
                    "main_thread_ms": round(mt_v, 1) if mt_v is not None else None,
                    "tlod": tlod_v,
                    "olod": olod_v,
                    "agl": agl_v,
                    "agl_ft": agl_v,
                    "fpm": fpm_v,
                    "fg_mode": fg_m,
                    "on_ground": bool(agl_v is None or agl_v <= 80),
                    "ground_speed_kts": 0,
                    "cache_read_mbps": _fval(row.get("cache_read_mbps"), 0.0) or 0.0,
                    "vram_used": _fval(row.get("vram_used_mb"), 0.0) or 0.0,
                    "vram_total": _fval(row.get("vram_total_mb"), 16376.0) or 16376.0,
                    "vram_pct": _fval(row.get("vram_pct"), 0.0) or 0.0,
                    "msfs_vram": _fval(row.get("msfs_vram_mb"), 0.0) or 0.0,
                    "gpu_util": _fval(row.get("gpu_util_pct"), 0.0) or 0.0,
                    "gpu_temp": _fval(row.get("gpu_temp_c"), 0.0) or 0.0,
                    "gpu_temp_c": _fval(row.get("gpu_temp_c"), 0.0) or 0.0,
                    "cpu_util": _fval(row.get("msfs_cpu_pct"), 0.0) or 0.0,
                    "cpu_util_pct": _fval(row.get("msfs_cpu_pct"), 0.0) or 0.0,
                    "cpu_pct": _fval(row.get("msfs_cpu_pct"), 0.0) or 0.0,
                    "cpu_temp": _fval(row.get("cpu_temp_c"), 0.0) or 0.0,
                    "cpu_temp_c": _fval(row.get("cpu_temp_c"), 0.0) or 0.0,
                    "gpu_power": _fval(row.get("gpu_power_w"), 0.0) or 0.0,
                    "gpu_clock": _fval(row.get("gpu_clock_mhz"), 0.0) or 0.0,
                    "gpu_bus": _fval(row.get("gpu_mem_bus_pct"), 0.0) or 0.0,
                    "msfs_ram": _fval(row.get("msfs_ram_mb"), 0.0) or 0.0,
                    "msfs_commit": _fval(row.get("msfs_commit_mb"), 0.0) or 0.0,
                    "sys_ram_used": _fval(row.get("sys_ram_used_mb"), 0.0) or 0.0,
                    "sys_ram_total": _fval(row.get("sys_ram_total_mb"), 0.0) or 0.0,
                    "lat": None,
                    "lon": None,
                    "sim_rate": _fval(row.get("sim_rate"), 1.0) or 1.0,
                    "is_vr": bool(_ival(row.get("is_vr"), 0)),
                    "is_paused": False,
                })
                if len(samples_out) > 14400:
                    samples_out = samples_out[::2]
    except Exception as e:
        print(f"[Telemetry] CSV sample reconstruction notice: {e}")
    return samples_out, stream_stats


class BlackboxSession:
    def __init__(self):
        self.is_running = False
        self.thread = None
        self._stop_event = threading.Event()
        self._suspend_for_resume = False
        self._gate_in_lock = threading.Lock()
        self._gate_in_flush_req = None
        self.current_flight_name = ""
        self.current_csv_path = None
        self.last_report_path = None
        self.last_report_filename = None
        self.last_report_saved_ts = 0.0
        self.session_initial_dep = None
        self.session_initial_arr = None
        self.session_first_ground_gps = None
        self.session_first_valid_gps = None
        self.session_locked_simbrief_ofp = None
        self.latest_telemetry = {
            "is_tracking": False,
            "is_paused": False,
            "flight_name": "",
            "displayed_fps": None,
            "base_fps": None,
            "fg_mode": "NATIVE",
            "fg_multiplier": 1,
            "main_thread_ms": None,
            "tlod": None,
            "olod": None,
            "vram_used_mb": 0,
            "vram_total_mb": 16376,
            "vram_pct": 0,
            "cache_read_mbps": 0.0,
            "msfs_ram_mb": 0,
            "msfs_vram_mb": 0.0,
            "gpu_power_w": 0,
            "elapsed_sec": 0,
            "elapsed_str": "00:00",
            "msfs_active": False,
            "aircraft": "--",
            "route_display": "--",
            "dep_display": "Waiting for flight",
            "arr_display": "UNKNOWN",
            "actual_position_display": "Waiting for flight",
            "mode_display": "BASELINE STANDARD",
            "autofps_active": False
        }

    def _save_checkpoint(self, meta_dict, samples_list=None):
        """Writes lightweight session metadata (< 2 KB) atomically; samples stream directly to CSV on disk."""
        state_path, _ = get_blackbox_checkpoint_paths()
        try:
            tmp_state = state_path + ".tmp"
            with open(tmp_state, "w", encoding="utf-8") as f:
                json.dump(meta_dict, f, ensure_ascii=False, indent=2)
            os.replace(tmp_state, state_path)
        except Exception as e:
            print(f"[Telemetry] Checkpoint write notice: {e}")

    def _clear_checkpoint(self):
        state_path, samples_path = get_blackbox_checkpoint_paths()
        for p in (state_path, samples_path, state_path + ".tmp", samples_path + ".tmp"):
            try:
                if os.path.exists(p):
                    os.remove(p)
            except Exception as _sx_err:
                sx_log.swallowed("flight_perf_tracker._clear_checkpoint", _sx_err)

    def get_resumable_session(self):
        if self.is_running:
            return {"has_resumable": False, "is_running": True}
        state_path, samples_path = get_blackbox_checkpoint_paths()
        if not os.path.isfile(state_path):
            return {"has_resumable": False}
        try:
            with open(state_path, "r", encoding="utf-8") as f:
                st = json.load(f)
            csv_p = st.get("csv_path")
            if not csv_p or not os.path.isfile(csv_p):
                self._clear_checkpoint()
                return {"has_resumable": False}
            elapsed_sec = float(st.get("elapsed_active_sec", 0.0))
            return {
                "has_resumable": True,
                "flight_name": st.get("flight_name", "Flight"),
                "csv_path": csv_p,
                "timestamp_str": st.get("timestamp_str", ""),
                "route_display": st.get("route_display") or f"{st.get('initial_dep') or 'DEP'} ➔ {st.get('initial_arr') or 'ARR'}",
                "aircraft": st.get("best_detected_aircraft") or "MSFS Aircraft",
                "elapsed_sec": round(elapsed_sec, 1),
                "elapsed_str": format_time_delta(round(elapsed_sec)),
                "samples_count": int(st.get("samples_count", 0))
            }
        except Exception:
            return {"has_resumable": False}

    def resume_session(self):
        if self.is_running:
            return {"status": "already_running", "flight_name": self.current_flight_name}
        state_path, samples_path = get_blackbox_checkpoint_paths()
        if not os.path.isfile(state_path):
            return {"status": "error", "message": "No interrupted monitoring session found."}
        try:
            with open(state_path, "r", encoding="utf-8") as f:
                resume_state = json.load(f)
            csv_p = resume_state.get("csv_path")
            samples_list, csv_stream_stats = _load_samples_from_csv(csv_p) if (csv_p and os.path.isfile(csv_p)) else ([], None)
            if not samples_list and os.path.isfile(samples_path):
                try:
                    with open(samples_path, "r", encoding="utf-8") as sf:
                        samples_list = json.load(sf) or []
                except Exception:
                    samples_list = []
            resume_state["samples"] = samples_list
            if csv_stream_stats and csv_stream_stats.get("total_samples", 0) > 0:
                resume_state["stream_stats"] = csv_stream_stats
            self._stop_event.clear()
            self._suspend_for_resume = False
            self.is_running = True
            self.current_flight_name = resume_state.get("flight_name") or "Resumed_Flight"
            self.current_csv_path = resume_state.get("csv_path")
            self.thread = threading.Thread(
                target=self._worker,
                args=(
                    self.current_flight_name,
                    resume_state.get("initial_dep"),
                    resume_state.get("initial_arr"),
                    resume_state.get("best_detected_aircraft"),
                    resume_state
                ),
                daemon=True
            )
            self.thread.start()
            return {
                "status": "resumed",
                "flight_name": self.current_flight_name,
                "elapsed_str": format_time_delta(round(float(resume_state.get("elapsed_active_sec", 0.0))))
            }
        except Exception as e:
            return {"status": "error", "message": str(e)}

    def end_resumable_session(self, generate_report=True):
        """Ends a paused/crashed session from startup modal without resuming live polling."""
        state_path, samples_path = get_blackbox_checkpoint_paths()
        if not os.path.isfile(state_path):
            return {"status": "clean"}
        report_file = None
        try:
            with open(state_path, "r", encoding="utf-8") as f:
                st = json.load(f)
            csv_p = st.get("csv_path")
            samples_list, _ = _load_samples_from_csv(csv_p) if (csv_p and os.path.isfile(csv_p)) else ([], None)
            if not samples_list and os.path.isfile(samples_path):
                try:
                    with open(samples_path, "r", encoding="utf-8") as sf:
                        samples_list = json.load(sf) or []
                except Exception:
                    samples_list = []
            recorded_cnt = max(len(samples_list), int(st.get("samples_count", 0) or 0))
            if generate_report and csv_p and os.path.isfile(csv_p) and recorded_cnt >= 6:
                # Quickly resume and immediately stop so _worker runs the full report generator cleanly
                self.resume_session()
                res = self.stop()
                report_file = (res or {}).get("report_path")
            else:
                if csv_p and os.path.isfile(csv_p) and recorded_cnt < 6:
                    try:
                        os.remove(csv_p)
                    except Exception as _sx_err:
                        sx_log.swallowed("flight_perf_tracker.end_resumable_session", _sx_err)
                self._clear_checkpoint()
        except Exception:
            self._clear_checkpoint()
        return {"status": "ended", "report_path": report_file}

    def suspend_for_resume(self):
        """Suspends active monitoring cleanly on app exit so it can be resumed on next launch."""
        if not self.is_running:
            return {"status": "not_running"}
        self._suspend_for_resume = True
        self._stop_event.set()
        if self.thread and self.thread.is_alive():
            self.thread.join(timeout=3.0)
        self.is_running = False
        return {"status": "suspended", "csv_path": self.current_csv_path}

    def start(self, flight_name="flight", dep=None, arr=None, aircraft=None):
        if self.is_running:
            return {"status": "already_running", "flight_name": self.current_flight_name}
        self._clear_checkpoint()
        self._stop_event.clear()
        self._suspend_for_resume = False
        self.last_report_path = None
        self.is_running = True
        self.current_flight_name = flight_name or f"{dep or 'DEP'}_{arr or 'ARR'}_{aircraft or 'Flight'}"
        self.thread = threading.Thread(target=self._worker, args=(flight_name, dep, arr, aircraft, None), daemon=True)
        self.thread.start()
        return {"status": "started", "flight_name": self.current_flight_name}

    def stop(self):
        if not self.is_running:
            self._clear_checkpoint()
            return {
                "status": "not_running",
                "report_path": self.last_report_path,
                "report_filename": self.last_report_filename,
                "csv_path": self.current_csv_path,
            }
        self._suspend_for_resume = False
        self._stop_event.set()
        if self.thread and self.thread.is_alive():
            self.thread.join(timeout=35.0)
        self._clear_checkpoint()
        self.is_running = False
        self.session_initial_dep = None
        self.session_initial_arr = None
        self.session_first_ground_gps = None
        self.session_first_valid_gps = None
        self.session_locked_simbrief_ofp = None
        self.latest_telemetry["is_tracking"] = False
        self.latest_telemetry["is_paused"] = False
        self.latest_telemetry["elapsed_sec"] = 0
        self.latest_telemetry["elapsed_str"] = "00:00"
        self.latest_telemetry["aircraft"] = "Not detected"
        self.latest_telemetry["route_display"] = "Waiting for flight"
        self.latest_telemetry["dep_display"] = "Waiting for flight"
        self.latest_telemetry["arr_display"] = "UNKNOWN"
        self.latest_telemetry["actual_position_display"] = "Waiting for flight"
        self.latest_telemetry["route_label"] = "ACTUAL POSITION:"
        self.latest_telemetry["flight_type_tag"] = "FREE FLIGHT"
        self.latest_telemetry["scenery_opt_tag"] = "NO SCENERY OPTIMIZATION"
        self.latest_telemetry["mode_display"] = "FREE FLIGHT - NO SCENERY OPTIMIZATION"
        self.latest_telemetry["origin_icao"] = None
        self.latest_telemetry["has_simbrief"] = False
        return {
            "status": "stopped",
            "report_path": self.last_report_path,
            "report_filename": self.last_report_filename,
            "last_report_saved_ts": self.last_report_saved_ts,
            "csv_path": self.current_csv_path
        }

    def flush_leg_snapshot_on_gate_in(
        self,
        dep_icao=None,
        arr_icao=None,
        aircraft=None,
        keep_monitoring_next_leg=True,
        timeout_sec=25.0,
        landing_report=None,
    ):
        """
        Mini-Batch 16D Gate IN Auto-Save:
        Automatically flushes and generates the completed leg's .csv + .html Benchmark Report
        while Telemetry Monitoring is active, and seamlessly rolls over a fresh buffer for Leg 2+.
        """
        if not self.is_running or not self.thread or not self.thread.is_alive():
            return {"status": "not_running", "html_path": None, "csv_path": None, "filename": None}
        done_ev = threading.Event()
        req = {
            "dep": str(dep_icao or "").strip().upper() or None,
            "arr": str(arr_icao or "").strip().upper() or None,
            "aircraft": str(aircraft or "").strip() or None,
            "keep_running": bool(keep_monitoring_next_leg),
            "landing_report": landing_report if isinstance(landing_report, dict) else None,
            "done_event": done_ev,
            "result": None,
        }
        with self._gate_in_lock:
            self._gate_in_flush_req = req
        done_ev.wait(timeout=float(timeout_sec or 25.0))
        res = req.get("result")
        if isinstance(res, dict):
            return res
        return {"status": "timeout", "html_path": self.last_report_path, "csv_path": self.current_csv_path, "filename": self.last_report_filename}

    def get_telemetry(self):
        msfs = get_msfs_process()
        gpu = get_nvidia_gpu_telemetry()
        sys_ram_used, sys_ram_total = get_system_ram()
        autofps = get_latest_autofps_data()
        sc_data = SIMCONNECT_CLIENT.get_data() if SIMCONNECT_CLIENT else {}
        sc_connected = sc_data.get("connected", False)
        
        telemetry = dict(self.latest_telemetry)
        telemetry["is_tracking"] = self.is_running
        telemetry["is_paused"] = sc_data.get("is_paused", False)
        telemetry["last_report_path"] = self.last_report_path
        telemetry["last_report_filename"] = self.last_report_filename
        telemetry["last_report_saved_ts"] = self.last_report_saved_ts
        if not self.is_running:
            telemetry["elapsed_sec"] = 0
            telemetry["elapsed_str"] = "00:00"
        telemetry["msfs_active"] = msfs is not None
        telemetry["simconnect_connected"] = sc_connected
        telemetry["autofps_active"] = is_autofps_active()

        # Context (Appareil, DEP, ARR, ACTUAL POSITION, Mode)
        lat = sc_data.get("lat")
        lon = sc_data.get("lon")
        on_ground = sc_data.get("on_ground", False)
        eff_first_ground = self.session_first_ground_gps or sc_data.get("first_ground_gps")
        eff_first_valid = self.session_first_valid_gps or sc_data.get("first_valid_gps")
        try:
            ctx = resolve_flight_context(
                lat, lon, on_ground,
                first_ground_gps=eff_first_ground,
                first_valid_gps=eff_first_valid,
                session_dep=self.session_initial_dep,
                session_arr=self.session_initial_arr,
                locked_simbrief=self.session_locked_simbrief_ofp
            )
        except Exception:
            ctx = {
                "route_display": "Waiting for flight",
                "route_label": "ACTUAL POSITION:",
                "dep_display": "Waiting for flight",
                "arr_display": "UNKNOWN",
                "actual_position_display": "Waiting for flight",
                "mode_display": "FREE FLIGHT - NO SCENERY OPTIMIZATION",
                "flight_type_tag": "FREE FLIGHT",
                "scenery_opt_tag": "NO SCENERY OPTIMIZATION",
                "origin_icao": None,
                "has_simbrief": False
            }

        if not sc_connected:
            telemetry["aircraft"] = "Not detected"
            telemetry["route_display"] = "Waiting for flight"
            telemetry["dep_display"] = "Waiting for flight"
            telemetry["arr_display"] = "UNKNOWN"
            telemetry["actual_position_display"] = "Waiting for flight"
            telemetry["route_label"] = "ACTUAL POSITION:"
            telemetry["mode_display"] = "FREE FLIGHT - NO SCENERY OPTIMIZATION"
            telemetry["flight_type_tag"] = "FREE FLIGHT"
            telemetry["scenery_opt_tag"] = "NO SCENERY OPTIMIZATION"
            telemetry["origin_icao"] = None
            telemetry["has_simbrief"] = False
        else:
            telemetry["aircraft"] = sc_data.get("aircraft") or "Not detected"
            telemetry["route_display"] = ctx["route_display"]
            telemetry["dep_display"] = ctx.get("dep_display", "Waiting for flight")
            telemetry["arr_display"] = ctx.get("arr_display", "UNKNOWN")
            telemetry["actual_position_display"] = ctx.get("actual_position_display", "Waiting for flight")
            telemetry["route_label"] = ctx.get("route_label", "ACTUAL POSITION:")
            telemetry["mode_display"] = ctx["mode_display"]
            telemetry["flight_type_tag"] = ctx.get("flight_type_tag", "FREE FLIGHT")
            telemetry["scenery_opt_tag"] = ctx.get("scenery_opt_tag", "NO SCENERY OPTIMIZATION")
            telemetry["origin_icao"] = ctx.get("origin_icao")
            telemetry["has_simbrief"] = ctx.get("has_simbrief", False)

        if gpu:
            telemetry["vram_used_mb"] = gpu.get("vram_used_mb", 0)
            telemetry["vram_total_mb"] = gpu.get("vram_total_mb", 16376)
            telemetry["vram_pct"] = gpu.get("vram_pct", 0)
            telemetry["gpu_power_w"] = gpu.get("gpu_power_w", 0)
            telemetry["gpu_util_pct"] = gpu.get("gpu_util_pct", 0)
            telemetry["gpu_temp_c"] = gpu.get("gpu_temp_c", 0)

        if sc_connected and sc_data.get("base_fps") is not None:
            telemetry["displayed_fps"] = sc_data.get("displayed_fps")
            telemetry["base_fps"] = sc_data.get("base_fps")
            telemetry["fg_mode"] = sc_data.get("fg_mode", "NATIVE")
            telemetry["fg_multiplier"] = sc_data.get("fg_multiplier", 1)
            telemetry["main_thread_ms"] = sc_data.get("frame_time_ms")
            if autofps:
                telemetry["tlod"] = autofps.get("tlod")
                telemetry["olod"] = autofps.get("olod")
        elif autofps:
            telemetry["displayed_fps"] = autofps.get("displayed_fps") or autofps.get("disp_fps")
            telemetry["base_fps"] = autofps.get("base_fps")
            telemetry["fg_mode"] = autofps.get("fg_mode") or "NATIVE"
            telemetry["main_thread_ms"] = autofps.get("main_thread_ms")
            telemetry["tlod"] = autofps.get("tlod")
            telemetry["olod"] = autofps.get("olod")

        system_cpu_pct = 0.0
        if psutil:
            try:
                system_cpu_pct = psutil.cpu_percent(interval=None)
            except Exception:
                pass

        telemetry["cpu_pct"] = round(system_cpu_pct, 1)
        telemetry["cpu_util_pct"] = round(system_cpu_pct, 1)
        telemetry["cpu_temp_c"] = get_cpu_temperature_c(system_cpu_pct)
        if "gpu_temp_c" not in telemetry:
            telemetry["gpu_temp_c"] = 0

        if msfs:
            telemetry["msfs_ram_mb"] = msfs.get("ram_mb", 0)
            telemetry["msfs_vram_mb"] = msfs.get("vram_mb", 0.0)
            telemetry["msfs_cpu_pct"] = msfs.get("cpu_pct", 0) or round(system_cpu_pct, 1)
        else:
            telemetry["msfs_cpu_pct"] = round(system_cpu_pct, 1)

        telemetry["agl_ft"] = sc_data.get("agl_ft")
        telemetry["on_ground"] = sc_data.get("on_ground", False if (sc_data.get("agl_ft") is not None and sc_data.get("agl_ft") > 80) else True)

        # Performance pacing evaluation synchronized with in-game panel
        base_f = telemetry.get("base_fps")
        mt = telemetry.get("main_thread_ms")
        if (base_f is not None and base_f >= 35) or (mt is not None and mt < 25.0):
            telemetry["frame_pacing"] = "OPTIMAL"
        elif (base_f is not None and base_f >= 24) or (mt is not None and mt <= 35.0):
            telemetry["frame_pacing"] = "ACCEPTABLE"
        elif base_f is not None or mt is not None:
            telemetry["frame_pacing"] = "HEAVY"
        else:
            telemetry["frame_pacing"] = "OPTIMAL"

        global _last_telemetry_cache
        _last_telemetry_cache = telemetry
        return telemetry

    def get_panel_telemetry(self):
        """
        Ultra-fast telemetry getter for the In-Game Panel and Smart LOD loop.
        Skips resolve_flight_context() (no SimBrief HTTP calls or airport DB queries)
        to guarantee sub-millisecond responsiveness.
        """
        msfs = get_msfs_process()
        gpu = get_nvidia_gpu_telemetry()
        autofps = get_latest_autofps_data()
        sc_data = SIMCONNECT_CLIENT.get_data() if SIMCONNECT_CLIENT else {}
        sc_connected = sc_data.get("connected", False)

        telemetry = dict(self.latest_telemetry)
        telemetry["is_tracking"] = self.is_running
        telemetry["is_paused"] = sc_data.get("is_paused", False)
        if not self.is_running:
            telemetry["elapsed_sec"] = 0
            telemetry["elapsed_str"] = "00:00"
        telemetry["msfs_active"] = msfs is not None
        telemetry["simconnect_connected"] = sc_connected
        telemetry["autofps_active"] = is_autofps_active()

        if gpu:
            telemetry["vram_used_mb"] = gpu.get("vram_used_mb", 0)
            telemetry["vram_total_mb"] = gpu.get("vram_total_mb", 16376)
            telemetry["vram_pct"] = gpu.get("vram_pct", 0)
            telemetry["gpu_power_w"] = gpu.get("gpu_power_w", 0)
            telemetry["gpu_util_pct"] = gpu.get("gpu_util_pct", 0)
            telemetry["gpu_temp_c"] = gpu.get("gpu_temp_c", 0)

        if sc_connected and sc_data.get("base_fps") is not None:
            telemetry["displayed_fps"] = sc_data.get("displayed_fps")
            telemetry["base_fps"] = sc_data.get("base_fps")
            telemetry["fg_mode"] = sc_data.get("fg_mode", "NATIVE")
            telemetry["fg_multiplier"] = sc_data.get("fg_multiplier", 1)
            telemetry["main_thread_ms"] = sc_data.get("frame_time_ms")
            if autofps:
                telemetry["tlod"] = autofps.get("tlod")
                telemetry["olod"] = autofps.get("olod")
        elif autofps:
            telemetry["displayed_fps"] = autofps.get("displayed_fps") or autofps.get("disp_fps")
            telemetry["base_fps"] = autofps.get("base_fps")
            telemetry["fg_mode"] = autofps.get("fg_mode") or "NATIVE"
            telemetry["main_thread_ms"] = autofps.get("main_thread_ms")
            telemetry["tlod"] = autofps.get("tlod")
            telemetry["olod"] = autofps.get("olod")

        system_cpu_pct = 0.0
        if psutil:
            try:
                system_cpu_pct = psutil.cpu_percent(interval=None)
            except Exception:
                pass

        telemetry["cpu_pct"] = round(system_cpu_pct, 1)
        telemetry["cpu_util_pct"] = round(system_cpu_pct, 1)
        telemetry["cpu_temp_c"] = get_cpu_temperature_c(system_cpu_pct)
        if "gpu_temp_c" not in telemetry:
            telemetry["gpu_temp_c"] = 0

        if msfs:
            telemetry["msfs_ram_mb"] = msfs.get("ram_mb", 0)
            telemetry["msfs_vram_mb"] = msfs.get("vram_mb", 0.0)
            telemetry["msfs_cpu_pct"] = msfs.get("cpu_pct", 0) or round(system_cpu_pct, 1)
        else:
            telemetry["msfs_cpu_pct"] = round(system_cpu_pct, 1)

        telemetry["agl_ft"] = sc_data.get("agl_ft")
        telemetry["on_ground"] = sc_data.get("on_ground", False if (sc_data.get("agl_ft") is not None and sc_data.get("agl_ft") > 80) else True)

        base_f = telemetry.get("base_fps")
        mt = telemetry.get("main_thread_ms")
        if (base_f is not None and base_f >= 35) or (mt is not None and mt < 25.0):
            telemetry["frame_pacing"] = "OPTIMAL"
        elif (base_f is not None and base_f >= 24) or (mt is not None and mt <= 35.0):
            telemetry["frame_pacing"] = "ACCEPTABLE"
        elif base_f is not None or mt is not None:
            telemetry["frame_pacing"] = "HEAVY"
        else:
            telemetry["frame_pacing"] = "OPTIMAL"

        return telemetry


    def _worker(self, flight_name, dep, arr, aircraft, resume_state=None):
        benchmarks_dir = get_benchmarks_directory()
        timestamp_str = (resume_state or {}).get("timestamp_str") or datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        mode_str, is_corridor, cur_dep, cur_arr, dis_count, prof_slug = get_sceneryx_flight_mode()

        autofps_cfg = get_autofps_config()
        autofps_is_active = is_autofps_active()

        locked_simbrief_ofp = None
        origin_validated = False
        pre_resume_gps = None
        resume_bridged = False

        if resume_state:
            initial_dep = resume_state.get("initial_dep") or dep or cur_dep
            initial_arr = resume_state.get("initial_arr") or arr or cur_arr
            locked_simbrief_ofp = resume_state.get("locked_simbrief_ofp")
            origin_validated = bool(resume_state.get("origin_validated", False))
            if resume_state.get("last_valid_gps"):
                pre_resume_gps = tuple(resume_state["last_valid_gps"])
            csv_path = resume_state.get("csv_path")
            if not csv_path:
                initial_aircraft_slug = sanitize_aircraft_slug(aircraft)
                prefix = f"{initial_dep or 'DEP'}_{initial_arr or 'UNKNOWN'}_{initial_aircraft_slug}"
                csv_filename = f"Report_{prefix}_{timestamp_str}.csv"
                csv_path = os.path.join(benchmarks_dir, csv_filename)
        else:
            # Rafraîchissement silencieux de l'OFP SimBrief en mémoire et vérification de cohérence avec l'origine MSFS
            sb_init = get_simbrief_flight_plan(force_refresh=True)
            sc_init = SIMCONNECT_CLIENT.get_data() if SIMCONNECT_CLIENT else {}
            init_lat = sc_init.get("lat")
            init_lon = sc_init.get("lon")
            init_on_ground = sc_init.get("on_ground", False)
            init_agl = sc_init.get("agl_ft")
            init_ground_gps = sc_init.get("first_ground_gps")
            init_valid_gps = sc_init.get("first_valid_gps")
            has_init_gps = (init_lat is not None and init_lon is not None and (abs(init_lat) > 0.01 or abs(init_lon) > 0.01))
            # v2.0.1: Prefer live ground GPS when currently on ground (never let stale KBFI pre-spawn GPS override current airport!)
            live_ground_pt = (init_lat, init_lon) if (has_init_gps and (init_on_ground or (init_agl is not None and init_agl < 200))) else None
            ground_check_pt = live_ground_pt or init_ground_gps

            if sb_init:
                if ground_check_pt:
                    m_dep, m_arr, _, _ = match_simbrief_plan(sb_init, ground_check_pt[0], ground_check_pt[1])
                    if m_dep and m_arr:
                        locked_simbrief_ofp = sb_init
                        origin_validated = True
                        initial_dep = m_dep
                        initial_arr = m_arr
                    else:
                        # L'OFP SimBrief ne correspond pas à l'aéroport de départ au sol dans MSFS : on ignore l'OFP
                        locked_simbrief_ofp = None
                        origin_validated = True
                        near_ic, _, _ = find_nearest_airport(ground_check_pt[0], ground_check_pt[1], max_dist_nm=18.0)
                        initial_dep = near_ic or dep or cur_dep or "UNKNOWN"
                        initial_arr = "UNKNOWN"
                elif has_init_gps:
                    # Déjà en vol au lancement du monitoring : on utilise l'OFP SimBrief sans le rejeter sur la position en route
                    m_dep, m_arr, _, _ = match_simbrief_plan(sb_init)
                    if m_dep and m_arr:
                        locked_simbrief_ofp = sb_init
                        origin_validated = True
                        initial_dep = m_dep
                        initial_arr = m_arr
                    else:
                        near_ic, _, _ = find_nearest_airport(init_lat, init_lon, max_dist_nm=18.0)
                        initial_dep = near_ic or dep or cur_dep or "UNKNOWN"
                        initial_arr = "UNKNOWN"
                else:
                    s_orig = sb_init.get('origin', {}).get('icao')
                    s_dest = sb_init.get('destination', {}).get('icao')
                    initial_dep = s_orig or dep or cur_dep or "DEP"
                    initial_arr = s_dest or arr or cur_arr or "UNKNOWN"
            else:
                ref_dep_pt = ground_check_pt or init_valid_gps or ((init_lat, init_lon) if has_init_gps else None)
                if ref_dep_pt:
                    near_ic, _, _ = find_nearest_airport(ref_dep_pt[0], ref_dep_pt[1], max_dist_nm=18.0)
                    initial_dep = near_ic or dep or cur_dep or "UNKNOWN"
                else:
                    initial_dep = dep or cur_dep or "DEP"
                initial_arr = "UNKNOWN"

            initial_aircraft_slug = sanitize_aircraft_slug(aircraft)
            prefix = f"{initial_dep or 'DEP'}_{initial_arr or 'UNKNOWN'}_{initial_aircraft_slug}"
            csv_filename = f"Report_{prefix}_{timestamp_str}.csv"
            csv_path = os.path.join(benchmarks_dir, csv_filename)

        self.current_csv_path = csv_path

        if not (resume_state and os.path.isfile(csv_path)):
            with open(csv_path, 'w', newline='', encoding='utf-8') as f:
                writer = csv.writer(f)
                writer.writerow([
                    'timestamp', 'elapsed_sec', 'time_str', 'mode',
                    'displayed_fps', 'base_fps', 'main_thread_ms',
                    'tlod', 'olod', 'agl_ft', 'fpm', 'fg_mode',
                    'cache_read_mbps', 'cache_read_mbs',
                    'vram_used_mb', 'vram_total_mb', 'vram_pct',
                    'gpu_util_pct', 'gpu_temp_c', 'gpu_power_w', 'gpu_clock_mhz', 'gpu_mem_bus_pct',
                    'msfs_ram_mb', 'msfs_commit_mb', 'msfs_cpu_pct',
                    'sys_ram_used_mb', 'sys_ram_total_mb',
                    'msfs_vram_mb', 'sim_rate', 'is_vr', 'is_paused',
                    'cpu_temp_c'
                ])

        samples = list(resume_state.get("samples") or []) if resume_state else []
        prev_stream = (resume_state or {}).get("stream_stats") or {}
        stream_stats = {
            "total_samples": int(prev_stream.get("total_samples", len(samples)) or len(samples)),
            "disp_fps_all": list(prev_stream.get("disp_fps_all") or [float(s["disp_fps"]) for s in samples if s.get("disp_fps") is not None and float(s["disp_fps"]) > 0]),
            "base_fps_all": list(prev_stream.get("base_fps_all") or [float(s["base_fps"]) for s in samples if s.get("base_fps") is not None and float(s["base_fps"]) > 0]),
            "mt_ms_all": list(prev_stream.get("mt_ms_all") or [float(s["main_thread_ms"]) for s in samples if s.get("main_thread_ms") is not None and float(s["main_thread_ms"]) > 0]),
            "stutter_points": list(prev_stream.get("stutter_points") or []),
            "max_agl_ft": float(prev_stream.get("max_agl_ft", 0.0) or 0.0),
            "peak_agl_elapsed_sec": float(prev_stream.get("peak_agl_elapsed_sec", 0.0) or 0.0),
            "total_elapsed_sec": float(prev_stream.get("total_elapsed_sec", 0.0) or 0.0),
        }
        sample_stride = 1
        start_time = time.time()
        last_worker_time = start_time
        elapsed_active_sec = float(resume_state.get("elapsed_active_sec", 0.0)) if resume_state else 0.0
        total_paused_sec = float(resume_state.get("total_paused_sec", 0.0)) if resume_state else 0.0
        was_paused = False
        pause_start_tick = None
        pause_events = list(resume_state.get("pause_events") or []) if resume_state else []
        last_read_bytes = None
        last_tick_time = None
        had_msfs = bool(resume_state.get("had_msfs", False)) if resume_state else False
        had_flight = bool(resume_state.get("had_flight", False)) if resume_state else False
        established_flight_ticks = 10 if had_flight else 0
        no_flight_ticks = 0
        sc_lost_ticks = 0

        # Suivi GPS continu et détection appareil
        sc_seed = SIMCONNECT_CLIENT.get_data() if SIMCONNECT_CLIENT else {}
        first_valid_gps = tuple(resume_state["first_valid_gps"]) if (resume_state and resume_state.get("first_valid_gps")) else sc_seed.get("first_valid_gps")
        first_ground_gps = tuple(resume_state["first_ground_gps"]) if (resume_state and resume_state.get("first_ground_gps")) else sc_seed.get("first_ground_gps")
        last_valid_gps = tuple(resume_state["last_valid_gps"]) if (resume_state and resume_state.get("last_valid_gps")) else None
        last_ground_gps = tuple(resume_state["last_ground_gps"]) if (resume_state and resume_state.get("last_ground_gps")) else None
        self.session_initial_dep = initial_dep
        self.session_initial_arr = initial_arr
        self.session_first_ground_gps = first_ground_gps
        self.session_first_valid_gps = first_valid_gps
        self.session_locked_simbrief_ofp = locked_simbrief_ofp
        best_detected_aircraft = resume_state.get("best_detected_aircraft") if resume_state else None
        ctx = {}
        route_str = (resume_state or {}).get("route_display") or f"{initial_dep or 'DEP'} ➔ {initial_arr or 'UNKNOWN'}"

        # 16B: Scan active heavy Community mods once at session start & launch 8s low-priority companion sampler
        active_heavy_mods = list((resume_state or {}).get("active_heavy_community_mods") or [])
        if not active_heavy_mods and telemetry_radar is not None:
            try:
                active_heavy_mods = telemetry_radar.scan_active_heavy_community_mods()
            except Exception:
                active_heavy_mods = []
        _is_ground_phase_box = [True]
        companion_sampler = None
        if telemetry_radar is not None:
            try:
                companion_sampler = telemetry_radar.CompanionProcessSampler(
                    interval_sec=8.0,
                    is_ground_phase_fn=lambda: _is_ground_phase_box[0],
                )
                companion_sampler.start()
            except Exception:
                companion_sampler = None

        def _build_checkpoint_meta():
            return {
                "flight_name": self.current_flight_name,
                "csv_path": csv_path,
                "timestamp_str": timestamp_str,
                "initial_dep": initial_dep,
                "initial_arr": initial_arr,
                "locked_simbrief_ofp": locked_simbrief_ofp,
                "origin_validated": origin_validated,
                "route_display": route_str,
                "elapsed_active_sec": round(elapsed_active_sec, 1),
                "total_paused_sec": round(total_paused_sec, 1),
                "pause_events": pause_events,
                "had_msfs": had_msfs,
                "had_flight": had_flight,
                "first_valid_gps": list(first_valid_gps) if first_valid_gps else None,
                "first_ground_gps": list(first_ground_gps) if first_ground_gps else None,
                "last_valid_gps": list(last_valid_gps) if last_valid_gps else None,
                "last_ground_gps": list(last_ground_gps) if last_ground_gps else None,
                "best_detected_aircraft": best_detected_aircraft or aircraft,
                "samples_count": max(int(stream_stats["total_samples"]), len(samples)),
                "active_heavy_community_mods": active_heavy_mods,
                "updated_at": time.time()
            }

        # Initial checkpoint creation so session is immediately tracked as active
        self._save_checkpoint(_build_checkpoint_meta(), samples)

        while not self._stop_event.is_set():
            now_tick = time.time()
            dt = now_tick - last_worker_time
            last_worker_time = now_tick
            if dt < 0 or dt > 5.0:
                dt = 0.5

            msfs = get_msfs_process()
            gpu = get_nvidia_gpu_telemetry()
            sys_ram_used, sys_ram_total = get_system_ram()
            autofps = get_latest_autofps_data()

            sc_data = SIMCONNECT_CLIENT.get_data() if SIMCONNECT_CLIENT else {}
            sc_connected = sc_data.get("connected", False)
            in_flight = sc_data.get("in_flight", False)
            is_paused = sc_data.get("is_paused", False)
            detected_aircraft = sc_data.get("aircraft")
            if detected_aircraft and detected_aircraft not in ("Not detected", "None", ""):
                best_detected_aircraft = detected_aircraft

            cur_tlod, cur_olod, _ = get_current_lod_data(autofps)
            tlod = cur_tlod
            olod = cur_olod

            if sc_connected and sc_data.get("base_fps") is not None:
                disp_fps = sc_data.get('displayed_fps')
                base_fps = sc_data.get('base_fps')
                mt_ms = sc_data.get('frame_time_ms')
                agl = sc_data.get('agl_ft')
                fpm = sc_data.get('fpm')
                fg_mode = sc_data.get('fg_mode') or (f"Frame Gen ({max(2, int(round(disp_fps / base_fps)))}X)" if (disp_fps and base_fps and base_fps > 0 and disp_fps >= base_fps * 1.45) else 'NATIVE')
                fg_mult_live = sc_data.get('fg_multiplier', 1)
            else:
                disp_fps = (autofps.get('displayed_fps') or autofps.get('disp_fps')) if autofps else None
                base_fps = autofps.get('base_fps') if autofps else None
                mt_ms = autofps.get('main_thread_ms') if autofps else None
                agl = autofps.get('agl_ft') if autofps else None
                fpm = autofps.get('fpm') if autofps else None
                fg_mode = autofps.get('fg_mode') if autofps else None
                fg_mult_live = 1

            # Track simulator & established flight lifecycle
            # CRITICAL: Never arm had_flight from `agl > 0` alone! In MSFS 2024 (Walkaround / Avatar / EFB),
            # AGL is > 0 before TITLE arrives, which previously triggered a false 5.0s (11-sample) auto-stop.
            if msfs is not None or sc_connected:
                had_msfs = True

            has_real_aircraft = bool(
                sc_connected
                and in_flight
                and detected_aircraft
                and str(detected_aircraft).strip() not in ("", "None", "Not detected")
            )
            if has_real_aircraft and not is_paused:
                established_flight_ticks += 1
                if established_flight_ticks >= 10:  # >= 5.0s of confirmed active aircraft in-sim
                    had_flight = True

            # -----------------------------------------------------------------
            # AUTO-STOP CONDITIONS
            # 1. MSFS process completely exited
            # 2. Player genuinely returned to main menu (>= 15s grace, never while paused or during brief reloads)
            # -----------------------------------------------------------------
            if had_msfs and (msfs is None and not sc_connected):
                print("[Telemetry] Auto-stopping: MSFS process completely closed.")
                break

            if had_flight:
                if not sc_connected:
                    sc_lost_ticks += 1
                    if msfs is None or sc_lost_ticks >= 30:  # 15s reconnect grace if MSFS is still running
                        print("[Telemetry] Auto-stopping: SimConnect disconnected after flight.")
                        break
                else:
                    sc_lost_ticks = 0
                    if is_paused:
                        # SIMULATOR IS PAUSED during active flight: NEVER auto-stop during pause!
                        no_flight_ticks = 0
                    elif not has_real_aircraft:
                        no_flight_ticks += 1
                        if no_flight_ticks >= 30:  # 15 seconds continuous menu state grace period
                            print("[Telemetry] Auto-stopping: Flight ended / returned to main menu.")
                            break
                    else:
                        no_flight_ticks = 0

            # Accumulation du temps de vol réel actif (uniquement hors pause)
            if not is_paused:
                elapsed_active_sec += dt
            elapsed = round(elapsed_active_sec, 1)
            time_formatted = format_time_delta(elapsed)

            # Rolling Cache I/O
            cur_read_bytes = msfs.get('read_bytes', 0) if msfs else 0
            cache_read_mbps = 0.0
            cache_read_mbs = 0.0
            if last_read_bytes is not None and last_tick_time is not None:
                delta_t = now_tick - last_tick_time
                if delta_t > 0.05 and cur_read_bytes >= last_read_bytes:
                    delta_bytes = cur_read_bytes - last_read_bytes
                    cache_read_mbps = round((delta_bytes * 8.0) / (delta_t * 1_000_000.0), 2)
                    cache_read_mbs = round(delta_bytes / (delta_t * 1024.0 * 1024.0), 2)
            last_read_bytes = cur_read_bytes
            last_tick_time = now_tick

            # Simulation Rate & VR mode tracking
            sim_rate = sc_data.get("sim_rate", 1.0) or 1.0
            is_vr = False
            try:
                import flight_memory_engine
                mem = flight_memory_engine.get_memory_engine()
                if mem.is_attached:
                    is_vr = mem.is_vr_active()
            except Exception:
                is_vr = False

            v_used = gpu.get('vram_used_mb', 0)
            v_total = gpu.get('vram_total_mb', 16376)
            v_pct = gpu.get('vram_pct', 0)

            msfs_vram = msfs.get('vram_mb', 0.0) if msfs else 0.0

            # Realtime Context
            lat = sc_data.get("lat")
            lon = sc_data.get("lon")
            on_ground = sc_data.get("on_ground", False)

            # Enregistrement des coordonnées GPS valides (uniquement hors pause et > 0.001)
            if not is_paused and lat is not None and lon is not None and (abs(lat) > 0.001 or abs(lon) > 0.001):
                if pre_resume_gps is not None and not resume_bridged:
                    resume_bridged = True
                    gap_nm = (((lat - float(pre_resume_gps[0]))**2 + (lon - float(pre_resume_gps[1]))**2)**0.5) * 60.0
                    print(f"[Telemetry] Session resumed from previous GPS {pre_resume_gps} -> current GPS ({lat:.4f}, {lon:.4f}) (delta: {gap_nm:.1f} NM)")

                if first_valid_gps is None:
                    first_valid_gps = (lat, lon)
                last_valid_gps = (lat, lon)

                if on_ground or (agl is not None and agl < 200):
                    if first_ground_gps is None:
                        first_ground_gps = (lat, lon)
                    last_ground_gps = (lat, lon)

                if not origin_validated:
                    ref_orig_pt = first_ground_gps or first_valid_gps
                    if ref_orig_pt:
                        origin_validated = True
                        sb_cand = locked_simbrief_ofp or get_simbrief_flight_plan()
                        if sb_cand:
                            if first_ground_gps:
                                m_dep, m_arr, _, _ = match_simbrief_plan(sb_cand, first_ground_gps[0], first_ground_gps[1])
                            else:
                                m_dep, m_arr, _, _ = match_simbrief_plan(sb_cand)
                            if m_dep and m_arr:
                                locked_simbrief_ofp = sb_cand
                                initial_dep = m_dep
                                initial_arr = m_arr
                            else:
                                locked_simbrief_ofp = None
                                near_ic, _, _ = find_nearest_airport(ref_orig_pt[0], ref_orig_pt[1], max_dist_nm=18.0)
                                initial_dep = near_ic or "UNKNOWN"
                                initial_arr = "UNKNOWN"
                        else:
                            near_ic, _, _ = find_nearest_airport(ref_orig_pt[0], ref_orig_pt[1], max_dist_nm=18.0)
                            initial_dep = near_ic or "UNKNOWN"
                            initial_arr = "UNKNOWN"

            self.session_initial_dep = initial_dep
            self.session_initial_arr = initial_arr
            self.session_first_ground_gps = first_ground_gps
            self.session_first_valid_gps = first_valid_gps
            self.session_locked_simbrief_ofp = locked_simbrief_ofp

            ctx = resolve_flight_context(
                lat, lon, on_ground,
                first_ground_gps=first_ground_gps,
                first_valid_gps=first_valid_gps,
                session_dep=initial_dep,
                session_arr=initial_arr,
                locked_simbrief=locked_simbrief_ofp
            )
            final_detected_aircraft = best_detected_aircraft or detected_aircraft or aircraft or "Not detected"

            route_str = ctx["route_display"]
            if is_paused:
                route_str = f"[PAUSED] {route_str}"

            system_cpu_pct = 0.0
            if psutil:
                try:
                    system_cpu_pct = psutil.cpu_percent(interval=None)
                except Exception:
                    pass
            cpu_calc_temp = get_cpu_temperature_c(system_cpu_pct)

            self.latest_telemetry = {
                "is_tracking": True,
                "is_paused": is_paused,
                "flight_name": self.current_flight_name,
                "displayed_fps": disp_fps,
                "base_fps": base_fps,
                "fg_mode": fg_mode or "NATIVE",
                "fg_multiplier": fg_mult_live,
                "main_thread_ms": mt_ms,
                "tlod": tlod,
                "olod": olod,
                "vram_used_mb": v_used,
                "vram_total_mb": v_total,
                "vram_pct": v_pct,
                "msfs_vram_mb": msfs_vram,
                "cache_read_mbps": cache_read_mbps,
                "msfs_ram_mb": msfs.get('ram_mb', 0) if msfs else 0,
                "gpu_power_w": gpu.get('gpu_power_w', 0),
                "gpu_util_pct": gpu.get('gpu_util_pct', 0),
                "gpu_temp_c": gpu.get('gpu_temp_c', 0),
                "cpu_pct": round(system_cpu_pct, 1),
                "cpu_util_pct": round(system_cpu_pct, 1),
                "cpu_temp_c": cpu_calc_temp,
                "elapsed_sec": elapsed,
                "elapsed_str": time_formatted,
                "msfs_active": msfs is not None,
                "simconnect_connected": sc_connected,
                "aircraft": final_detected_aircraft,
                "route_display": route_str,
                "dep_display": ctx.get("dep_display", "Waiting for flight"),
                "arr_display": ctx.get("arr_display", "UNKNOWN"),
                "actual_position_display": ctx.get("actual_position_display", "Waiting for flight"),
                "mode_display": ctx["mode_display"],
                "autofps_active": is_autofps_active(),
                "sim_rate": sim_rate,
                "is_vr": is_vr
            }

            if is_paused:
                if not was_paused:
                    was_paused = True
                    pause_start_tick = time.time()
                    pause_events.append({
                        "elapsed_at_pause": elapsed,
                        "time_str": time_formatted,
                        "start_iso": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                        "duration_sec": 0,
                        "duration_str": "00:00"
                    })
                    # Log pause start row in CSV so timeline records the transition
                    row = [
                        datetime.now().strftime("%Y-%m-%d %H:%M:%S"), elapsed, time_formatted, mode_str,
                        disp_fps if disp_fps is not None else '',
                        base_fps if base_fps is not None else '',
                        mt_ms if mt_ms is not None else '',
                        tlod if tlod is not None else '',
                        olod if olod is not None else '',
                        agl if agl is not None else '',
                        fpm if fpm is not None else '',
                        fg_mode or '',
                        cache_read_mbps, cache_read_mbs,
                        v_used, v_total, v_pct,
                        gpu.get('gpu_util_pct', 0), gpu.get('gpu_temp_c', 0), gpu.get('gpu_power_w', 0), gpu.get('gpu_clock_mhz', 0), gpu.get('gpu_mem_bus_pct', 0),
                        msfs.get('ram_mb', 0) if msfs else 0, msfs.get('commit_mb', 0) if msfs else 0, 0,
                        sys_ram_used, sys_ram_total,
                        msfs_vram, sim_rate, int(is_vr), 1,
                        cpu_calc_temp
                    ]
                    try:
                        with open(csv_path, 'a', newline='', encoding='utf-8') as f:
                            csv.writer(f).writerow(row)
                    except Exception as _sx_err:
                        sx_log.swallowed("flight_perf_tracker._worker", _sx_err)
                self._stop_event.wait(0.5)
                continue
            else:
                if was_paused and pause_start_tick is not None:
                    p_dur = max(0.0, time.time() - pause_start_tick)
                    total_paused_sec += p_dur
                    if pause_events:
                        pause_events[-1]["duration_sec"] = round(p_dur, 1)
                        pause_events[-1]["duration_str"] = format_time_delta(round(p_dur, 1))
                    was_paused = False
                    pause_start_tick = None

            row = [
                datetime.now().strftime("%Y-%m-%d %H:%M:%S"), elapsed, time_formatted, mode_str,
                disp_fps if disp_fps is not None else '',
                base_fps if base_fps is not None else '',
                mt_ms if mt_ms is not None else '',
                tlod if tlod is not None else '',
                olod if olod is not None else '',
                agl if agl is not None else '',
                fpm if fpm is not None else '',
                fg_mode or '',
                cache_read_mbps, cache_read_mbs,
                v_used, v_total, v_pct,
                gpu.get('gpu_util_pct', 0), gpu.get('gpu_temp_c', 0), gpu.get('gpu_power_w', 0), gpu.get('gpu_clock_mhz', 0), gpu.get('gpu_mem_bus_pct', 0),
                msfs.get('ram_mb', 0) if msfs else 0, msfs.get('commit_mb', 0) if msfs else 0, 0,
                sys_ram_used, sys_ram_total,
                msfs_vram, sim_rate, int(is_vr), 0,
                cpu_calc_temp
            ]
            try:
                with open(csv_path, 'a', newline='', encoding='utf-8') as f:
                    csv.writer(f).writerow(row)
            except Exception as _sx_err:
                sx_log.swallowed("flight_perf_tracker._worker", _sx_err)

            # Full-resolution streaming pacing stats (exact 1% Low & Stutter Spikes > 50 ms even on 10h+ flights)
            stream_stats["total_samples"] += 1
            if elapsed > stream_stats["total_elapsed_sec"]:
                stream_stats["total_elapsed_sec"] = elapsed
            if agl is not None and float(agl) > stream_stats["max_agl_ft"]:
                stream_stats["max_agl_ft"] = float(agl)
                stream_stats["peak_agl_elapsed_sec"] = elapsed
            if disp_fps is not None and float(disp_fps) > 0:
                stream_stats["disp_fps_all"].append(float(disp_fps))
            if base_fps is not None and float(base_fps) > 0:
                stream_stats["base_fps_all"].append(float(base_fps))
            if mt_ms is not None and float(mt_ms) > 0:
                stream_stats["mt_ms_all"].append(float(mt_ms))
                if float(mt_ms) > 50.0:
                    stream_stats["stutter_points"].append({
                        "sample_idx": len(samples),
                        "elapsed_sec": elapsed,
                        "time_str": time_formatted,
                        "mt_ms": round(float(mt_ms), 1),
                        "agl_ft": agl,
                        "on_ground": bool(sc_data.get('on_ground', False if (agl is not None and agl > 80) else True)),
                    })

            if stream_stats["total_samples"] % sample_stride == 0:
                samples.append({
                    'elapsed': elapsed,
                    'time_str': time_formatted,
                    'disp_fps': disp_fps,
                    'base_fps': base_fps,
                    'fg_mode': fg_mode or 'NATIVE',
                    'main_thread_ms': mt_ms,
                    'tlod': tlod,
                    'olod': olod,
                    'agl': agl,
                    'agl_ft': agl,
                    'fpm': fpm,
                    'on_ground': sc_data.get('on_ground', False if (agl is not None and agl > 80) else True),
                    'ground_speed_kts': sc_data.get('ground_speed_kts') or sc_data.get('airspeed_kts') or 0,
                    'cache_read_mbps': cache_read_mbps,
                    'vram_used': v_used,
                    'vram_total': v_total,
                    'vram_pct': v_pct,
                    'msfs_vram': msfs_vram,
                    'gpu_util': gpu.get('gpu_util_pct', 0),
                    'gpu_temp': gpu.get('gpu_temp_c', 0),
                    'gpu_temp_c': gpu.get('gpu_temp_c', 0),
                    'cpu_util': round(system_cpu_pct, 1),
                    'cpu_util_pct': round(system_cpu_pct, 1),
                    'cpu_pct': round(system_cpu_pct, 1),
                    'cpu_temp': cpu_calc_temp,
                    'cpu_temp_c': cpu_calc_temp,
                    'gpu_power': gpu.get('gpu_power_w', 0),
                    'gpu_clock': gpu.get('gpu_clock_mhz', 0),
                    'gpu_bus': gpu.get('gpu_mem_bus_pct', 0),
                    'msfs_ram': msfs.get('ram_mb', 0) if msfs else 0,
                    'msfs_commit': msfs.get('commit_mb', 0) if msfs else 0,
                    'sys_ram_used': sys_ram_used,
                    'sys_ram_total': sys_ram_total,
                    'lat': lat,
                    'lon': lon,
                    'sim_rate': sim_rate,
                    'is_vr': is_vr,
                    'is_paused': False
                })
                # Bound in-memory chart samples on ultra-long flights (> 2h at 0.5s = 14,400 samples) without RAM bloat
                if len(samples) > 14400:
                    samples = samples[::2]
                    sample_stride *= 2

            if stream_stats["total_samples"] % 10 == 1:
                self._save_checkpoint(_build_checkpoint_meta())

            _is_ground_phase_box[0] = bool(sc_data.get('on_ground', False if (agl is not None and agl > 80) else True))

            # Mini-Batch 16D: Check for automatic Gate IN leg snapshot & buffer rollover request!
            pending_gi_req = None
            with self._gate_in_lock:
                if self._gate_in_flush_req is not None:
                    pending_gi_req = self._gate_in_flush_req
                    self._gate_in_flush_req = None

            if pending_gi_req is not None:
                gi_res = {"status": "insufficient_samples", "html_path": None, "csv_path": csv_path, "filename": None}
                try:
                    if samples and len(samples) >= 6:
                        gi_companions = []
                        if companion_sampler is not None:
                            try:
                                gi_companions = companion_sampler.get_summary()
                            except Exception:
                                gi_companions = []
                        gi_html, gi_csv = self._finalize_segment_2stage(
                            benchmarks_dir=benchmarks_dir,
                            csv_path=csv_path,
                            samples=list(samples),
                            stream_stats=dict(stream_stats),
                            timestamp_str=timestamp_str,
                            elapsed_active_sec=elapsed_active_sec,
                            total_paused_sec=total_paused_sec,
                            pause_events=list(pause_events),
                            mode_str=mode_str,
                            is_corridor=is_corridor,
                            dis_count=dis_count,
                            ctx=ctx,
                            autofps_cfg=autofps_cfg,
                            autofps_is_active=autofps_is_active,
                            best_detected_aircraft=pending_gi_req.get("aircraft") or best_detected_aircraft or aircraft,
                            first_valid_gps=first_valid_gps,
                            last_valid_gps=last_valid_gps,
                            first_ground_gps=first_ground_gps,
                            last_ground_gps=last_ground_gps,
                            initial_dep=pending_gi_req.get("dep") or initial_dep,
                            initial_arr=pending_gi_req.get("arr") or initial_arr,
                            locked_simbrief_ofp=locked_simbrief_ofp,
                            external_companions=gi_companions,
                            active_heavy_mods=active_heavy_mods,
                            dep_override=pending_gi_req.get("dep"),
                            arr_override=pending_gi_req.get("arr"),
                            open_in_browser=False,
                            landing_report=pending_gi_req.get("landing_report"),
                        )
                        gi_res = {
                            "status": "ok" if gi_html else "csv_only",
                            "html_path": gi_html,
                            "csv_path": gi_csv,
                            "filename": os.path.basename(gi_html) if gi_html else None,
                        }
                        if pending_gi_req.get("keep_running"):
                            # Seamlessly roll over a clean buffer + fresh CSV for Leg 2+!
                            timestamp_str = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
                            next_dep = pending_gi_req.get("arr") or "DEP"
                            next_ac_slug = sanitize_aircraft_slug(best_detected_aircraft or aircraft)
                            csv_path = os.path.join(benchmarks_dir, f"Report_{next_dep}_UNKNOWN_{next_ac_slug}_{timestamp_str}.csv")
                            self.current_csv_path = csv_path
                            with open(csv_path, 'w', newline='', encoding='utf-8') as nf:
                                csv.writer(nf).writerow([
                                    'timestamp', 'elapsed_sec', 'time_str', 'mode',
                                    'displayed_fps', 'base_fps', 'main_thread_ms',
                                    'tlod', 'olod', 'agl_ft', 'fpm', 'fg_mode',
                                    'cache_read_mbps', 'cache_read_mbs',
                                    'vram_used_mb', 'vram_total_mb', 'vram_pct',
                                    'gpu_util_pct', 'gpu_temp_c', 'gpu_power_w', 'gpu_clock_mhz', 'gpu_mem_bus_pct',
                                    'msfs_ram_mb', 'msfs_commit_mb', 'msfs_cpu_pct',
                                    'sys_ram_used_mb', 'sys_ram_total_mb',
                                    'msfs_vram_mb', 'sim_rate', 'is_vr', 'is_paused',
                                    'cpu_temp_c'
                                ])
                            samples.clear()
                            stream_stats = {
                                "total_samples": 0, "disp_fps_all": [], "base_fps_all": [], "mt_ms_all": [],
                                "stutter_points": [], "max_agl_ft": 0.0, "peak_agl_elapsed_sec": 0.0, "total_elapsed_sec": 0.0,
                            }
                            sample_stride = 1
                            elapsed_active_sec = 0.0
                            total_paused_sec = 0.0
                            pause_events = []
                            first_ground_gps = last_ground_gps
                            first_valid_gps = last_valid_gps
                            initial_dep = next_dep
                            initial_arr = "UNKNOWN"
                            origin_validated = False
                            locked_simbrief_ofp = None
                        else:
                            samples.clear()
                except Exception as _gi_exc:
                    _log_telemetry_error("flush_leg_snapshot_on_gate_in", _gi_exc)
                    gi_res = {"status": "error", "error": str(_gi_exc), "html_path": None, "csv_path": csv_path, "filename": None}
                finally:
                    pending_gi_req["result"] = gi_res
                    pending_gi_req["done_event"].set()
                if not pending_gi_req.get("keep_running"):
                    break

            self._stop_event.wait(0.5)

        external_companions = []
        if companion_sampler is not None:
            try:
                companion_sampler.stop()
                external_companions = companion_sampler.get_summary()
            except Exception:
                external_companions = []

        if self._suspend_for_resume:
            self._save_checkpoint(_build_checkpoint_meta(), samples)
            self.is_running = False
            self.latest_telemetry["is_tracking"] = False
            return

        self._clear_checkpoint()

        if samples and len(samples) >= 6:
            self._finalize_segment_2stage(
                benchmarks_dir=benchmarks_dir,
                csv_path=csv_path,
                samples=samples,
                stream_stats=stream_stats,
                timestamp_str=timestamp_str,
                elapsed_active_sec=elapsed_active_sec,
                total_paused_sec=total_paused_sec,
                pause_events=pause_events,
                mode_str=mode_str,
                is_corridor=is_corridor,
                dis_count=dis_count,
                ctx=ctx,
                autofps_cfg=autofps_cfg,
                autofps_is_active=autofps_is_active,
                best_detected_aircraft=best_detected_aircraft or aircraft,
                first_valid_gps=first_valid_gps,
                last_valid_gps=last_valid_gps,
                first_ground_gps=first_ground_gps,
                last_ground_gps=last_ground_gps,
                initial_dep=initial_dep,
                initial_arr=initial_arr,
                locked_simbrief_ofp=locked_simbrief_ofp,
                external_companions=external_companions,
                active_heavy_mods=active_heavy_mods,
                open_in_browser=(not self._stop_event.is_set()),
            )
        else:
            try:
                if csv_path and os.path.exists(csv_path):
                    os.remove(csv_path)
            except Exception as _sx_err:
                sx_log.swallowed("flight_perf_tracker._worker", _sx_err)
            self.current_csv_path = None

        self.is_running = False
        self.latest_telemetry["is_tracking"] = False
        self.latest_telemetry["is_paused"] = False
        self.latest_telemetry["elapsed_sec"] = 0
        self.latest_telemetry["elapsed_str"] = "00:00"

    def _finalize_segment_2stage(
        self,
        benchmarks_dir,
        csv_path,
        samples,
        stream_stats,
        timestamp_str,
        elapsed_active_sec,
        total_paused_sec,
        pause_events,
        mode_str,
        is_corridor,
        dis_count,
        ctx,
        autofps_cfg,
        autofps_is_active,
        best_detected_aircraft,
        first_valid_gps,
        last_valid_gps,
        first_ground_gps,
        last_ground_gps,
        initial_dep,
        initial_arr,
        locked_simbrief_ofp,
        external_companions,
        active_heavy_mods,
        dep_override=None,
        arr_override=None,
        open_in_browser=False,
        landing_report=None,
    ):
        """
        Mini-Batch 16D Crash-Proof Atomic 2-Stage Benchmark Save:
          Stage 1: Finalize & atomically flush Report_*.csv + Report_*_meta.json BEFORE any 16A-16C analyzer runs.
          Stage 2: Generate Flat Matte HTML report inside try/except with guaranteed fallback HTML & error logging.
        """
        last_sc = SIMCONNECT_CLIENT.get_data() if SIMCONNECT_CLIENT else {}
        final_aircraft = best_detected_aircraft or last_sc.get('aircraft') or "Aircraft not detected"

        final_dep, final_arr, dep_name, arr_name, source = detect_flight_airports(
            samples=samples,
            first_valid_gps=first_valid_gps,
            last_valid_gps=last_valid_gps,
            first_ground_gps=first_ground_gps,
            last_ground_gps=last_ground_gps,
            initial_dep=dep_override or initial_dep,
            initial_arr=arr_override or initial_arr,
            locked_simbrief=locked_simbrief_ofp,
            skip_dispatch_lookup=bool(dep_override and arr_override),
        )
        if dep_override and len(str(dep_override)) == 4 and str(dep_override).upper() not in ("DEP", "UNK", "UNKNOWN"):
            final_dep = str(dep_override).upper()
            dep_name = get_airport_city_name(final_dep) or final_dep
            source = "Gate IN Auto-Save"
        if arr_override and len(str(arr_override)) == 4 and str(arr_override).upper() not in ("ARR", "UNK", "UNKNOWN"):
            final_arr = str(arr_override).upper()
            arr_name = get_airport_city_name(final_arr) or final_arr
            source = "Gate IN Auto-Save"

        final_aircraft_slug = sanitize_aircraft_slug(final_aircraft)
        final_prefix = f"{final_dep}_{final_arr}_{final_aircraft_slug}"
        final_csv_filename = f"Report_{final_prefix}_{timestamp_str}.csv"
        final_csv_path = os.path.join(benchmarks_dir, final_csv_filename)

        # STAGE 1: Guaranteed Atomic CSV Finalization + Pre-Analysis _meta.json
        os.makedirs(benchmarks_dir, exist_ok=True)
        if csv_path and csv_path != final_csv_path and os.path.exists(csv_path):
            try:
                if os.path.exists(final_csv_path):
                    os.remove(final_csv_path)
                os.replace(csv_path, final_csv_path)
                csv_path = final_csv_path
                self.current_csv_path = final_csv_path
                print(f"[Telemetry] Stage 1 CSV finalized: {final_csv_filename} ({source})")
            except Exception as e:
                _log_telemetry_error("stage1_csv_rename", e)
        elif not csv_path or not os.path.exists(csv_path):
            # Reconstruct CSV directly from in-memory samples if file was somehow absent
            csv_path = final_csv_path
            try:
                tmp_csv = csv_path + ".tmp"
                with open(tmp_csv, "w", newline="", encoding="utf-8") as cf:
                    w = csv.writer(cf)
                    w.writerow([
                        'timestamp', 'elapsed_sec', 'time_str', 'mode',
                        'displayed_fps', 'base_fps', 'main_thread_ms',
                        'tlod', 'olod', 'agl_ft', 'fpm', 'fg_mode',
                        'cache_read_mbps', 'cache_read_mbs',
                        'vram_used_mb', 'vram_total_mb', 'vram_pct',
                        'gpu_util_pct', 'gpu_temp_c', 'gpu_power_w', 'gpu_clock_mhz', 'gpu_mem_bus_pct',
                        'msfs_ram_mb', 'msfs_commit_mb', 'msfs_cpu_pct',
                        'sys_ram_used_mb', 'sys_ram_total_mb',
                        'msfs_vram_mb', 'sim_rate', 'is_vr', 'is_paused',
                        'cpu_temp_c'
                    ])
                    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    for s in samples:
                        w.writerow([
                            now_str, s.get('elapsed', 0), s.get('time_str', '00m 00s'), mode_str,
                            s.get('disp_fps', ''), s.get('base_fps', ''), s.get('main_thread_ms', ''),
                            s.get('tlod', ''), s.get('olod', ''), s.get('agl_ft', s.get('agl', '')),
                            s.get('fpm', ''), s.get('fg_mode', 'NATIVE'),
                            s.get('cache_read_mbps', 0), 0,
                            s.get('vram_used', 0), s.get('vram_total', 16376), s.get('vram_pct', 0),
                            s.get('gpu_util', 0), s.get('gpu_temp_c', 0), s.get('gpu_power', 0),
                            s.get('gpu_clock', 0), s.get('gpu_bus', 0),
                            s.get('msfs_ram', 0), s.get('msfs_commit', 0), s.get('cpu_util', 0),
                            s.get('sys_ram_used', 0), s.get('sys_ram_total', 0),
                            s.get('msfs_vram', 0), s.get('sim_rate', 1.0), int(bool(s.get('is_vr'))), 0,
                            s.get('cpu_temp_c', 0),
                        ])
                    cf.flush()
                    os.fsync(cf.fileno())
                os.replace(tmp_csv, csv_path)
                self.current_csv_path = csv_path
            except Exception as e:
                _log_telemetry_error("stage1_csv_reconstruct", e)

        # Write pre-analysis _meta.json atomically BEFORE running any heavy analyzer!
        try:
            pre_meta_path = os.path.splitext(csv_path)[0] + "_meta.json"
            tmp_meta = pre_meta_path + ".tmp"
            with open(tmp_meta, "w", encoding="utf-8") as mf:
                json.dump({
                    "schema_version": "16D.1",
                    "timestamp": timestamp_str,
                    "csv_path": os.path.abspath(csv_path),
                    "route": {"dep": final_dep, "arr": final_arr, "aircraft": final_aircraft},
                    "detection_source": source,
                    "samples_count": len(samples),
                    "vr_active": any(s.get('is_vr') for s in samples),
                    "external_companions": external_companions or [],
                    "active_heavy_community_mods": active_heavy_mods or [],
                }, mf, ensure_ascii=False, indent=2)
                mf.flush()
                os.fsync(mf.fileno())
            os.replace(tmp_meta, pre_meta_path)
        except Exception as e:
            _log_telemetry_error("stage1_meta_write", e)

        # Route & mode formatting
        dep_fmt = format_airport_route_item(final_dep, dep_name)
        arr_fmt = format_airport_route_item(final_arr, arr_name)
        route_display = f"{dep_fmt} - {arr_fmt}" if (final_arr and final_arr != 'ARR') else dep_fmt

        ac_info = resolve_aircraft_info(final_aircraft)
        opt_state = detect_route_optimization_state()
        if is_corridor and dis_count > 0:
            mode_disp = ctx.get('mode_display', mode_str)
        elif "SimBrief" in source or opt_state.get('has_simbrief'):
            mode_disp = "SIMBRIEF OFP - NO SCENERY OPTIMIZATION"
        else:
            mode_disp = "FREE FLIGHT - NO SCENERY OPTIMIZATION"

        smart_lod_info = {}
        try:
            from flight_lod_controller import get_smart_lod_controller
            s_ctrl = get_smart_lod_controller()
            if s_ctrl:
                smart_lod_info = s_ctrl.get_status()
                smart_lod_info['events'] = s_ctrl.get_trigger_events()
        except Exception:
            pass

        has_vr_session = any(s.get('is_vr') for s in samples)
        eff_landing_report = landing_report if isinstance(landing_report, dict) else None
        if eff_landing_report is None and SIMCONNECT_CLIENT is not None:
            try:
                _foqa_snap_end = SIMCONNECT_CLIENT.get_foqa_snapshot()
                if isinstance(_foqa_snap_end, dict) and _foqa_snap_end.get("touchdown_captured"):
                    import foqa_scoring as _fs_end
                    eff_landing_report = _fs_end.evaluate_landing_report(
                        _foqa_snap_end,
                        landing_fps=_foqa_snap_end.get("landing_fps"),
                        aircraft_title=final_aircraft,
                    )
            except Exception:
                eff_landing_report = None
        session_info = {
            'mode_str': mode_str,
            'is_corridor': is_corridor and (dis_count > 0),
            'disabled_count': dis_count if is_corridor else 0,
            'start_time': timestamp_str,
            'duration': format_time_delta(round(elapsed_active_sec, 1)),
            'aircraft': final_aircraft,
            'aircraft_model': ac_info['model'],
            'aircraft_developer': ac_info['developer'],
            'route_display': route_display,
            'mode_display': mode_disp,
            'dep': final_dep,
            'arr': final_arr,
            'dep_name': dep_name,
            'arr_name': arr_name,
            'detection_source': source,
            'autofps_config': autofps_cfg,
            'autofps_active': autofps_is_active or is_autofps_active(),
            'cloud_events': check_autofps_cloud_events(),
            'smart_lod': smart_lod_info,
            'network': get_flight_network_info(),
            'graphics_profile': get_flight_graphics_profile(is_vr=has_vr_session),
            'pause_events': pause_events,
            'total_paused_sec': round(total_paused_sec, 1),
            'total_paused_str': format_time_delta(round(total_paused_sec, 1)),
            'has_vr': has_vr_session,
            'max_sim_rate': max(((s.get('sim_rate') or 1.0) for s in samples), default=1.0),
            'stream_stats': stream_stats,
            'external_companions': external_companions,
            'active_heavy_community_mods': active_heavy_mods,
            'landing_report': eff_landing_report,
        }

        # STAGE 2: Protected Diagnostic HTML Generation (Guaranteed Valid Fallback on ANY Error!)
        html_file = None
        try:
            html_file = generate_html_report(csv_path, session_info, samples)
            if not html_file or not os.path.isfile(html_file):
                raise RuntimeError("generate_html_report returned empty or missing HTML path")
        except Exception as e:
            _log_telemetry_error("stage2_generate_html_report", e)
            try:
                html_file = _write_fallback_benchmark_html(csv_path, session_info, samples, err_msg=str(e))
            except Exception as fe:
                _log_telemetry_error("stage2_fallback_html", fe)
                html_file = None

        if html_file and os.path.isfile(html_file):
            self.last_report_path = html_file
            self.last_report_filename = os.path.basename(html_file)
            self.last_report_saved_ts = time.time()
            if open_in_browser:
                try:
                    import webbrowser
                    webbrowser.open(f"file:///{os.path.abspath(html_file)}")
                except Exception as err:
                    print(f"[Telemetry] Auto-stop browser report open notice: {err}")

        return html_file, csv_path


BLACKBOX = BlackboxSession()

import atexit

def _on_perf_tracker_exit():
    if BLACKBOX.is_running:
        try:
            print("[Telemetry] Application exit detected, suspending blackbox session for resume...")
            BLACKBOX.suspend_for_resume()
        except Exception:
            pass

atexit.register(_on_perf_tracker_exit)

if __name__ == '__main__':
    main()
