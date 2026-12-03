#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""
Scenery X 2.0 | Mini-Batch 16C / 16G:
1. Decluttered 4-Block Flat Matte HTML Telemetry Briefing Generator
   - 100% solid opaque Flat Matte surfaces (#0B1120, #0F172A, #111827, 1px solid #1E293B, 6px-8px radii)
   - ZERO backdrop-filter, ZERO frosted rgba() cards, ZERO neon glows, ZERO middle-dots, ZERO red hovers
   - Block 1: Compact Flight & Scenery Context Header
   - Block 2: 5-Phase Flight Health Strip (GATE -> TAXI OUT -> CLIMB -> CRUISE -> APPROACH / TAXI IN)
   - Block 3: Surgical Root-Cause & Concrete Solution Cards (1 to 3 MAX)
   - Block 4: Active Add-on Radar Strip + 2 Collapsed <details> Accordions (4 Chart.js graphs w/ phase boundaries + Full HW & 32 Engine Settings)
2. Retroactive .CSV -> .HTML Batch Upgrader (`upgrade_all_existing_benchmarks`)
"""

from __future__ import annotations

import csv
import html as _html
import json
import os
import re
import shutil
from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence, Tuple

import benchmark_analyzer
import telemetry_radar


def _esc(val: Any) -> str:
    return _html.escape(str(val if val is not None else ""), quote=True)


def _strip_dots(val: Any) -> str:
    s = str(val if val is not None else "")
    s = re.sub(r"\s*[\u2022\u00b7]\s*", " / ", s)
    em = chr(8212)
    if em in s:
        s = re.sub(r"\s*" + em + r"\s*", " | ", s)
    return s


def _source_type_badge_style(src_type: str) -> Tuple[str, str, str, str]:
    st = str(src_type or "DEFAULT").upper()
    if st == "PAYWARE":
        return ("PAYWARE", "#4F46E5", "#FFFFFF", "#4F46E5")
    if st == "FREEWARE":
        return ("FREEWARE", "#0284C7", "#FFFFFF", "#0284C7")
    if st == "ASOBO_HANDCRAFTED":
        return ("ASOBO", "#2563EB", "#FFFFFF", "#2563EB")
    return ("DEFAULT", "#1E293B", "#E2E8F0", "#334155")


def _format_duration_short(sec: Optional[float]) -> str:
    if sec is None:
        return "--"
    total = max(0, int(round(float(sec))))
    h = total // 3600
    m = (total % 3600) // 60
    s = total % 60
    if h > 0:
        return f"{h}h {m:02d}m"
    if m > 0:
        return f"{m}m {s:02d}s"
    return f"{s}s"


def _format_size_compact(disk_mb: Optional[float], size_label: str = "") -> str:
    if disk_mb is not None and float(disk_mb) >= 1024.0:
        return f"{float(disk_mb) / 1024.0:.1f} GB"
    if disk_mb is not None and float(disk_mb) >= 1.0:
        return f"{float(disk_mb):.0f} MB"
    sl = str(size_label or "").strip()
    if sl and sl.lower() not in ("default", "streamed", "streamed / default", "unknown", "active", "n/a", "--"):
        return sl
    return ""


def _format_flight_duration_compact(dur_str: str, samples: Optional[List[Dict[str, Any]]] = None) -> str:
    """Converts '02:39:04' or '2h39m' or elapsed seconds into clean compact '2h 39m' / '42m'."""
    s = str(dur_str or "").strip()
    m_hms = re.match(r"^(\d+):(\d{2})(?::(\d{2}))?$", s)
    if m_hms:
        a = int(m_hms.group(1))
        b = int(m_hms.group(2))
        c = m_hms.group(3)
        if c is not None:
            h, m, sec = a, b, int(c)
        else:
            h, m, sec = 0, a, b
        if h > 0:
            return f"{h}h {m:02d}m"
        if m > 0:
            return f"{m}m {sec:02d}s" if sec > 0 else f"{m}m"
        return f"{sec}s"
    if s and s != "00:00":
        return s
    if samples:
        try:
            max_el = max(float(x.get("elapsed") or x.get("elapsed_sec") or 0.0) for x in samples)
            return _format_duration_short(max_el)
        except Exception:
            pass
    return "--"


def _compute_phase_boundary_markers(
    samples: List[Dict[str, Any]],
    phases: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Maps 16A phase start elapsed_s to sample indices for vertical Chart.js boundary lines."""
    if not samples or not phases:
        return []
    sample_elapsed: List[float] = []
    for i, s in enumerate(samples):
        v = s.get("elapsed")
        if v is None:
            v = s.get("elapsed_sec")
        try:
            sample_elapsed.append(float(v))
        except Exception:
            sample_elapsed.append(i * 0.5)

    short_labels = {
        "GATE_APRON": "GATE",
        "TAXI_OUT": "TAXI OUT",
        "TAKEOFF_CLIMB": "CLIMB",
        "CRUISE": "CRUISE",
        "APPROACH_LANDING": "APPROACH",
    }
    colors = {
        "GATE_APRON": "#64748B",
        "TAXI_OUT": "#38BDF8",
        "TAKEOFF_CLIMB": "#10B981",
        "CRUISE": "#818CF8",
        "APPROACH_LANDING": "#F59E0B",
    }
    boundaries: List[Dict[str, Any]] = []
    first_seen = False
    for p in phases:
        if not p.get("present"):
            continue
        start_el = p.get("start_elapsed_s")
        if start_el is None:
            continue
        # Find closest sample index
        best_idx = 0
        best_diff = 1e12
        st_f = float(start_el)
        for idx, el in enumerate(sample_elapsed):
            d = abs(el - st_f)
            if d < best_diff:
                best_diff = d
                best_idx = idx
        if not first_seen:
            first_seen = True
            # Still include first marker at idx 0 if useful, or only phase transitions > 0
            if best_idx == 0:
                continue
        pid = p.get("phase_id", "")
        boundaries.append({
            "idx": best_idx,
            "label": short_labels.get(pid, pid),
            "color": colors.get(pid, "#64748B"),
        })
    return boundaries


def _build_flat_matte_settings_html(session_info: Dict[str, Any]) -> Tuple[str, int]:
    """Builds Flat Matte solid HTML for the Graphics Profile & 32 Engine Settings inside Accordion 2."""
    gp = (session_info or {}).get("graphics_profile") or {}
    settings = gp.get("settings") or []
    prof_name = _strip_dots(gp.get("name") or "MSFS Active Profile")
    prof_mode = _strip_dots(gp.get("mode") or ("VR" if (session_info or {}).get("has_vr") else "2D Desktop"))

    color_map = {
        "emerald": "#10B981",
        "cyan": "#38BDF8",
        "amber": "#F59E0B",
        "rose": "#EF4444",
        "slate": "#94A3B8",
    }

    if not settings:
        return (
            '<div style="background:#0B1120; border:1px solid #1E293B; border-radius:6px; padding:12px 14px; color:#94A3B8; font-size:12px;">'
            'No UserCfg.opt engine graphics profile snapshot was recorded for this session.'
            '</div>',
            0,
        )

    cards_html = []
    for s in settings:
        if not isinstance(s, dict):
            continue
        s_name = _esc(_strip_dots(s.get("name") or s.get("key") or "Setting"))
        s_val = _esc(_strip_dots(s.get("value") or s.get("raw_value") or "--"))
        s_lbl = _esc(_strip_dots(s.get("rating_label") or ""))
        s_col = color_map.get(str(s.get("rating_color") or "").lower(), "#94A3B8")
        tag_html = (
            f'<span style="font-size:9.5px; font-weight:700; color:{s_col}; background:#0F172A; '
            f'border:1px solid #334155; border-radius:4px; padding:1px 6px; text-transform:uppercase;">{s_lbl}</span>'
            if s_lbl else ""
        )
        cards_html.append(
            f'<div style="background:#0B1120; border:1px solid #1E293B; border-radius:6px; padding:8px 10px; display:flex; flex-direction:column; gap:4px;">'
            f'<div style="display:flex; justify-content:space-between; align-items:center; gap:6px;">'
            f'<span style="color:#94A3B8; font-size:10px; font-weight:700; text-transform:uppercase; letter-spacing:0.3px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap;" title="{s_name}">{s_name}</span>'
            f'{tag_html}'
            f'</div>'
            f'<div style="color:#F8FAFC; font-size:12.5px; font-weight:700; word-break:break-word;">{s_val}</div>'
            f'</div>'
        )

    block = (
        f'<div style="margin-top:16px;">'
        f'<div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; margin-bottom:10px;">'
        f'<div style="display:flex; align-items:center; gap:8px; flex-wrap:wrap;">'
        f'<span style="font-size:11px; font-weight:800; color:#F8FAFC; text-transform:uppercase; letter-spacing:0.6px;">ACTIVE GRAPHICS PROFILE</span>'
        f'<span style="background:#059669; color:#FFFFFF; border:1px solid #059669; border-radius:4px; padding:2px 8px; font-size:10.5px; font-weight:700;">{_esc(prof_name)}</span>'
        f'</div>'
        f'<span style="background:#111827; color:#94A3B8; border:1px solid #1E293B; border-radius:4px; padding:2px 8px; font-size:10.5px; font-weight:700; text-transform:uppercase;">{_esc(prof_mode)}</span>'
        f'</div>'
        f'<div style="display:grid; grid-template-columns:repeat(auto-fill, minmax(195px, 1fr)); gap:8px;">'
        f'{"".join(cards_html)}'
        f'</div>'
        f'</div>'
    )
    return block, len(cards_html)


def render_flat_matte_html_report(
    csv_path: str,
    session_info: Dict[str, Any],
    samples: List[Dict[str, Any]],
    analysis_v2: Dict[str, Any],
    chart_data: Dict[str, Any],
    kpi_cards: List[Dict[str, Any]],
    flight_events: List[Dict[str, Any]],
    smart_lod_events: Optional[List[Dict[str, Any]]] = None,
) -> str:
    """
    Renders the Mini-Batch 16E Minimalist 3-Section Flat Matte HTML Diagnostic Briefing
    plus 3 collapsed <details> accordions (all closed by default):
      - Section 1: Clean 1-Line Flight Header (route, clean airport pills, concise sub-line)
      - Section 2: Ultra-Clean 5-Phase Strip (4px solid top bar + 3 crisp rows, zero clutter)
      - Section 3: Max 1 or 2 Razor-Sharp 3-Line Diagnostic Cards
      - Accordion 1 (Closed): Active Add-ons, Companions & Nearby Scenery (brand-deduplicated)
      - Accordion 2 (Closed): Telemetry Charts (FPS, VRAM, LOD & I/O)
      - Accordion 3 (Closed): Hardware Summary & MSFS Graphics Profile (+ per-phase LOD summary)
    100% solid opaque Flat Matte surfaces, zero backdrop-filter, zero rgba(), zero middle-dots.
    """
    si = session_info or {}
    a2 = analysis_v2 or {}
    ctx = a2.get("pacing_context") or {}
    sc = a2.get("scenery_correlation") or {}
    origin = sc.get("origin") or {}
    dest = sc.get("destination") or {}
    phases = a2.get("phases") or []
    verdicts = (a2.get("verdicts") or [])[:2]

    clean_companions = a2.get("clean_companions") or benchmark_analyzer.format_clean_companions(
        a2.get("external_companions") or si.get("external_companions") or []
    )
    clean_mods = a2.get("clean_community_mods") or benchmark_analyzer.deduplicate_community_mods_clean(
        a2.get("active_heavy_community_mods") or si.get("active_heavy_community_mods") or []
    )

    dep_raw = str((a2.get("route") or {}).get("dep") or origin.get("icao") or si.get("dep") or "").strip().upper()
    arr_raw = str((a2.get("route") or {}).get("arr") or dest.get("icao") or si.get("arr") or "").strip().upper()
    dep_valid = bool(dep_raw and len(dep_raw) == 4 and dep_raw not in ("DEP", "UNKNOWN", "UNK"))
    arr_valid = bool(arr_raw and len(arr_raw) == 4 and arr_raw not in ("ARR", "UNKNOWN", "UNK"))
    dep_icao = dep_raw if dep_valid else "ORIGIN"
    arr_icao = arr_raw if arr_valid else ""

    ac_model = _strip_dots(si.get("aircraft_model") or si.get("aircraft") or "MSFS Aircraft")
    start_time_str = _strip_dots(si.get("start_time") or "").replace("_", " ")
    m_date_short = re.match(r"^(\d{4}-\d{2}-\d{2})\s+(\d{2})-(\d{2})", start_time_str)
    recorded_short = f"{m_date_short.group(1)} {m_date_short.group(2)}:{m_date_short.group(3)}" if m_date_short else start_time_str
    dur_compact = _format_flight_duration_compact(str(si.get("duration") or ""), samples=samples)

    # --- SECTION 1: CLEAN 1-LINE HEADER ---
    airport_pills: List[str] = []
    if dep_valid:
        o_lbl, o_bg, o_fg, o_bd = _source_type_badge_style(origin.get("source_type", "DEFAULT"))
        airport_pills.append(
            f'<span class="ap-pill" style="background:{o_bg}; color:{o_fg}; border-color:{o_bd};">'
            f'{_esc(dep_icao)} {_esc(o_lbl)}</span>'
        )
    if arr_valid:
        d_lbl, d_bg, d_fg, d_bd = _source_type_badge_style(dest.get("source_type", "DEFAULT"))
        airport_pills.append(
            f'<span class="ap-pill" style="background:{d_bg}; color:{d_fg}; border-color:{d_bd};">'
            f'{_esc(arr_icao)} {_esc(d_lbl)}</span>'
        )

    is_vr = bool(ctx.get("is_vr") or si.get("has_vr"))
    target_fps = float(ctx.get("target_fps") or ctx.get("max_fps_cap") or (30.0 if is_vr else 60.0))
    target_ms = float(ctx.get("target_frame_budget_ms") or round(1000.0 / target_fps, 1))
    fg_mult = int(ctx.get("frame_gen_multiplier") or 1)
    target_i = int(round(target_fps))
    disp_mode_tag = "VR" if is_vr else "2D"
    if fg_mult >= 2:
        mode_sub_txt = f"{disp_mode_tag} ({target_i} FPS Target / {target_i * fg_mult} FG)"
    else:
        mode_sub_txt = f"{disp_mode_tag} ({target_i} FPS Target)"

    iso_enabled = bool(sc.get("isolation_enabled"))
    iso_mode = str(sc.get("isolation_mode") or "ALL_ACTIVE").upper()
    if iso_enabled:
        iso_txt = f"{iso_mode.title()} Isolation ON" if iso_mode in ("DIRECT", "CORRIDOR") else "Isolation ON"
        iso_col = "#10B981"
    else:
        iso_txt = "Isolation OFF"
        iso_col = "#F59E0B"

    # --- SECTION 2: ULTRA-CLEAN 5-PHASE STRIP (4px TOP BAR + 3 CRISP ROWS) ---
    phase_short_names = {
        "GATE_APRON": "GATE",
        "TAXI_OUT": "TAXI OUT",
        "TAKEOFF_CLIMB": "CLIMB",
        "CRUISE": "CRUISE",
        "APPROACH_LANDING": "APPROACH / IN",
    }
    phase_cards_html: List[str] = []
    for p in phases:
        pid = p.get("phase_id", "")
        p_title = phase_short_names.get(pid, p.get("label", pid))
        present = bool(p.get("present"))
        health = str(p.get("health_status") or ("OPTIMAL" if present else "NO_DATA")).upper()

        if not present:
            phase_cards_html.append(
                f'<div class="phase-card phase-unflown">'
                f'<div class="phase-row-1">'
                f'<span class="phase-title-wrap"><span class="phase-dot" style="background:#475569;"></span><span class="phase-name">{_esc(p_title)}</span></span>'
                f'<span class="phase-dur">--</span>'
                f'</div>'
                f'<div class="phase-unflown-body">Not flown</div>'
                f'</div>'
            )
            continue

        if health == "OPTIMAL":
            acc = "#10B981"
        elif health == "STRESSED":
            acc = "#F59E0B"
        else:
            acc = "#EF4444"

        b_avg_val = p.get("base_fps_avg")
        b_p5_val = p.get("base_fps_p5")
        b_avg = f"{float(b_avg_val):.1f}" if b_avg_val is not None else "--"
        b_p5 = f"{float(b_p5_val):.1f}" if b_p5_val is not None else "--"
        d_avg = p.get("displayed_fps_avg")
        fg_tag = (
            f'<span class="phase-fg-tag">{float(d_avg):.0f} FG</span>'
            if (d_avg and b_avg_val and float(d_avg) >= float(b_avg_val) * 1.35)
            else ""
        )

        mt_val = p.get("mainthread_ms_avg")
        mt_str = f"{float(mt_val):.1f} ms" if mt_val is not None else "-- ms"
        if mt_val is not None and float(mt_val) > (target_ms + 8.0):
            mt_col = "#EF4444"
        elif mt_val is not None and float(mt_val) > (target_ms + 2.5):
            mt_col = "#F59E0B"
        else:
            mt_col = "#94A3B8"

        v_pct = p.get("vram_pct_peak")
        v_pct_str = f"{int(round(float(v_pct)))}% VRAM" if v_pct is not None else "-- VRAM"
        if v_pct is not None and float(v_pct) >= 94.0:
            v_col = "#EF4444"
        elif v_pct is not None and float(v_pct) >= 88.0:
            v_col = "#F59E0B"
        else:
            v_col = "#94A3B8"

        dur_p = _format_duration_short(p.get("duration_s"))

        phase_cards_html.append(
            f'<div class="phase-card">'
            f'<div class="phase-row-1">'
            f'<span class="phase-title-wrap"><span class="phase-dot" style="background:{acc};"></span><span class="phase-name">{_esc(p_title)}</span></span>'
            f'<span class="phase-dur">{_esc(dur_p)}</span>'
            f'</div>'
            f'<div class="phase-row-2">'
            f'<span class="phase-fps">{b_avg} <span class="phase-fps-unit">FPS</span></span>'
            f'<span class="phase-low">{b_p5} low</span>'
            f'{fg_tag}'
            f'</div>'
            f'<div class="phase-row-3">'
            f'<span class="phase-sub-item" style="color:{mt_col};">{mt_str}</span>'
            f'<span class="phase-sub-item" style="color:{v_col};">{v_pct_str}</span>'
            f'</div>'
            f'</div>'
        )

    # --- SECTION 3: MAX 1 OR 2 RAZOR-SHARP 3-LINE DIAGNOSTIC CARDS ---
    verdict_cards_html: List[str] = []
    for v in verdicts:
        sev = str(v.get("severity") or "MEDIUM").upper()
        if sev == "CRITICAL":
            s_acc = "#EF4444"
        elif sev == "HIGH":
            s_acc = "#F59E0B"
        elif sev == "OPTIMAL":
            s_acc = "#10B981"
        else:
            s_acc = "#38BDF8"

        v_title = _esc(_strip_dots(v.get("brief_title") or v.get("headline") or "DIAGNOSTIC FINDING"))
        v_cause = _esc(_strip_dots(v.get("brief_cause") or v.get("measured_evidence") or ""))
        v_fix = _esc(_strip_dots(v.get("brief_fix") or v.get("concrete_solution") or ""))
        fix_border = "#10B981" if sev == "OPTIMAL" else "#38BDF8"
        fix_prefix = "Status:" if sev == "OPTIMAL" else "Fix:"

        verdict_cards_html.append(
            f'<div class="verdict-card">'
            f'<div class="verdict-title-row">'
            f'<span class="verdict-dot" style="background:{s_acc};"></span>'
            f'<span class="verdict-headline">{v_title}</span>'
            f'</div>'
            f'<div class="verdict-cause">{v_cause}</div>'
            f'<div class="verdict-fix">'
            f'<span class="verdict-fix-lbl" style="color:{fix_border};">{fix_prefix}</span> '
            f'<span class="verdict-fix-txt">{v_fix}</span>'
            f'</div>'
            f'</div>'
        )

    # --- ACCORDION 1 (CLOSED BY DEFAULT): ACTIVE ADD-ONS, COMPANIONS & NEARBY SCENERY ---
    comp_pills: List[str] = []
    for c in clean_companions:
        cn = _esc(_strip_dots(c.get("clean_name") or "Companion"))
        cpu_p = float(c.get("cpu_pct_peak") or 0.0)
        ram_lbl = _esc(_strip_dots(c.get("ram_label") or "0 MB"))
        comp_pills.append(
            f'<span class="radar-chip" style="border-color:#334155; background:#1E293B; color:#E2E8F0;">'
            f'{cn} | {cpu_p:.1f}% CPU / {ram_lbl}</span>'
        )
    if not comp_pills:
        comp_pills.append(
            '<span class="radar-chip" style="border-color:#334155; background:#1E293B; color:#94A3B8;">'
            'No external companion apps recorded</span>'
        )

    mod_pills: List[str] = []
    for m in clean_mods:
        mn = _esc(_strip_dots(m.get("clean_name") or "Mod"))
        is_apron = bool(m.get("is_apron_life"))
        if is_apron:
            bg_col, b_col, t_col = "#B45309", "#B45309", "#FFFFFF"
        else:
            bg_col, b_col, t_col = "#1E293B", "#334155", "#E2E8F0"
        mod_pills.append(
            f'<span class="radar-chip" style="border-color:{b_col}; background:{bg_col}; color:{t_col};">'
            f'{mn}</span>'
        )
    if not mod_pills:
        mod_pills.append(
            '<span class="radar-chip" style="border-color:#334155; background:#1E293B; color:#94A3B8;">'
            'No heavy ramp or traffic mods recorded</span>'
        )

    nearby_pkgs = sc.get("nearby_active_packages") or []
    nearby_pills: List[str] = []
    for npkg in nearby_pkgs[:6]:
        sz_clean = _format_size_compact(npkg.get("disk_size_mb"), str(npkg.get("size_label") or ""))
        if npkg.get("is_city_landmark"):
            lbl = f"{npkg.get('package_name')} (Landmark{', ' + sz_clean if sz_clean else ''})"
        else:
            st_lbl = str(npkg.get("source_type") or "").upper()
            st_part = f", {st_lbl}" if st_lbl and st_lbl != "DEFAULT" else ""
            sz_part = f", {sz_clean}" if sz_clean else ""
            lbl = f"{npkg.get('icao')} ({float(npkg.get('distance_nm') or 0):.1f} NM{st_part}{sz_part})"
        nearby_pills.append(
            f'<span class="radar-chip" style="border-color:#334155; background:#1E293B; color:#E2E8F0;">{_esc(_strip_dots(lbl))}</span>'
        )
    if not nearby_pills:
        nearby_pills.append(
            '<span class="radar-chip" style="border-color:#059669; background:#059669; color:#FFFFFF;">'
            '0 unisolated custom neighbors within 35 NM</span>'
        )

    addon_counts_parts = [
        f"{len(clean_companions)} app" + ("s" if len(clean_companions) != 1 else ""),
        f"{len(clean_mods)} mod" + ("s" if len(clean_mods) != 1 else ""),
    ]
    if nearby_pkgs:
        addon_counts_parts.append(f"{len(nearby_pkgs)} nearby")
    addon_summary_right = ", ".join(addon_counts_parts)

    # --- ACCORDION 3 (CLOSED BY DEFAULT): HARDWARE SUMMARY, PER-PHASE LOD & MSFS GRAPHICS PROFILE ---
    hw_cards_html = []
    for kc in kpi_cards:
        k_title = _esc(_strip_dots(kc.get("title") or ""))
        k_val = _strip_dots(kc.get("val_html") or _esc(kc.get("val_text") or "--"))
        k_sub = _esc(_strip_dots(kc.get("sub") or ""))
        k_col = kc.get("color") or "#38BDF8"
        hw_cards_html.append(
            f'<div class="hw-card">'
            f'<div class="hw-card-title">{k_title}</div>'
            f'<div class="hw-card-val" style="color:{k_col};">{k_val}</div>'
            f'<div class="hw-card-sub">{k_sub}</div>'
            f'</div>'
        )

    # Compact per-phase LOD & P95 detail table cleanly archived inside Accordion 3
    phase_detail_rows = []
    for p in phases:
        if not p.get("present"):
            continue
        pn = phase_short_names.get(p.get("phase_id", ""), p.get("label", ""))
        dur_p = _format_duration_short(p.get("duration_s"))
        mt_avg_s = f"{float(p['mainthread_ms_avg']):.1f} ms" if p.get("mainthread_ms_avg") is not None else "--"
        mt_p95_s = f"{float(p['mainthread_ms_p95']):.1f} ms" if p.get("mainthread_ms_p95") is not None else "--"
        tl_s = f"{int(round(p['tlod_avg']))}" if p.get("tlod_avg") is not None else "--"
        ol_s = f"{int(round(p['olod_avg']))}" if p.get("olod_avg") is not None else "--"
        v_mb = p.get("vram_rig_peak_mb")
        v_gb_s = f"{float(v_mb) / 1000.0:.1f} GB ({float(p.get('vram_pct_peak') or 0):.1f}%)" if v_mb is not None else "--"
        io_s = f"{float(p.get('io_stream_peak_mbps') or 0):.0f} Mbps"
        phase_detail_rows.append(
            f'<tr>'
            f'<td style="color:#F8FAFC; font-weight:700;">{_esc(pn)}</td>'
            f'<td style="color:#94A3B8;">{_esc(dur_p)}</td>'
            f'<td style="color:#CBD5E1;">{mt_avg_s} / {mt_p95_s}</td>'
            f'<td style="color:#38BDF8;">{tl_s} / {ol_s}</td>'
            f'<td style="color:#CBD5E1;">{v_gb_s}</td>'
            f'<td style="color:#94A3B8;">{io_s}</td>'
            f'</tr>'
        )
    phase_detail_table = ""
    if phase_detail_rows:
        phase_detail_table = (
            f'<div>'
            f'<div style="font-size:11px; font-weight:800; color:#F8FAFC; text-transform:uppercase; letter-spacing:0.6px; margin-bottom:8px;">'
            f'PER-PHASE LOD, P95 LATENCY &amp; PEAK I/O BREAKDOWN</div>'
            f'<div style="background:#0B1120; border:1px solid #1E293B; border-radius:6px; overflow-x:auto;">'
            f'<table class="flat-table"><thead><tr><th>Phase</th><th>Duration</th><th>MainThread (Avg / P95)</th><th>Avg TLOD / OLOD</th><th>Peak Rig VRAM</th><th>Peak Disk / Cache I/O</th></tr></thead>'
            f'<tbody>{"".join(phase_detail_rows)}</tbody></table></div></div>'
        )

    settings_html, settings_count = _build_flat_matte_settings_html(si)

    # Dynamic flight events compact table (inside Accordion 3 if events exist)
    events_html = ""
    if flight_events:
        ev_rows = []
        for ev in flight_events[:40]:
            alt_d = f"{int(ev['alt']):,} ft" if ev.get("alt") is not None else "--"
            ev_rows.append(
                f'<tr>'
                f'<td style="color:#94A3B8; font-weight:700;">{_esc(ev.get("time", "--"))}</td>'
                f'<td><span class="tag-pill" style="background:#111827; color:{_esc(ev.get("badge_color", "#CBD5E1"))}; border-color:#334155;">{_esc(ev.get("badge", "EVENT"))}</span></td>'
                f'<td style="color:#F8FAFC; font-weight:600;">{_esc(_strip_dots(ev.get("label", "")))}</td>'
                f'<td style="color:#38BDF8;">{alt_d}</td>'
                f'</tr>'
            )
        events_html = (
            f'<div style="margin-top:8px;">'
            f'<div style="font-size:11px; font-weight:800; color:#F8FAFC; text-transform:uppercase; letter-spacing:0.6px; margin-bottom:8px;">'
            f'FLIGHT TIMELINE EVENTS ({len(flight_events)})</div>'
            f'<div style="background:#0B1120; border:1px solid #1E293B; border-radius:6px; overflow-x:auto;">'
            f'<table class="flat-table"><thead><tr><th>Time</th><th>Type</th><th>Event</th><th>AGL</th></tr></thead>'
            f'<tbody>{"".join(ev_rows)}</tbody></table></div></div>'
        )

    # Smart LOD trigger log (if any)
    sl_log_html = ""
    if smart_lod_events:
        sl_rows = []
        for ev in smart_lod_events[-12:]:
            t_disp = _esc(ev.get("time_str") or ev.get("timestamp") or "--")
            old_t, new_t = ev.get("old_tlod"), ev.get("new_tlod")
            tlod_s = f"TLOD {old_t} -> {new_t}" if (old_t is not None and new_t is not None) else f"TLOD {ev.get('tlod', '--')}"
            sl_rows.append(
                f'<tr>'
                f'<td style="color:#94A3B8;">{t_disp}</td>'
                f'<td style="color:#38BDF8;">{_esc(ev.get("agl_ft", "--"))} ft</td>'
                f'<td style="color:#F472B6; font-weight:700;">{_esc(tlod_s)}</td>'
                f'<td style="color:#10B981;">{_esc(ev.get("fps", "--"))} FPS</td>'
                f'<td style="color:#CBD5E1;">{_esc(_strip_dots(ev.get("reason", "")))}</td>'
                f'</tr>'
            )
        sl_log_html = (
            f'<div style="margin-top:8px;">'
            f'<div style="font-size:11px; font-weight:800; color:#F8FAFC; text-transform:uppercase; letter-spacing:0.6px; margin-bottom:8px;">'
            f'SMART LOD TRIGGER LOG ({len(smart_lod_events)})</div>'
            f'<div style="background:#0B1120; border:1px solid #1E293B; border-radius:6px; overflow-x:auto;">'
            f'<table class="flat-table"><thead><tr><th>Time</th><th>AGL</th><th>TLOD</th><th>FPS</th><th>Reason</th></tr></thead>'
            f'<tbody>{"".join(sl_rows)}</tbody></table></div></div>'
        )

    # Phase boundaries for Chart.js vertical lines
    phase_boundaries = _compute_phase_boundary_markers(samples, phases)

    # Safe chart arrays JSON
    times_j = json.dumps(chart_data.get("times") or [])
    vr_iv_j = json.dumps(chart_data.get("vr_intervals") or [])
    pause_iv_j = json.dumps(chart_data.get("pause_intervals") or [])
    events_j = json.dumps(flight_events or [])
    phase_bounds_j = json.dumps(phase_boundaries)

    disp_fps_list = chart_data.get("disp_fps") or []
    base_fps_list = chart_data.get("base_fps") or []
    disp_fps_j = json.dumps(disp_fps_list)
    base_fps_j = json.dumps(base_fps_list)

    # Mini-Batch 16G STEP B: Smart Native Base FPS toggle | hide redundant duplicate FPS curve when no Frame Generation is active
    has_active_frame_gen = False
    if not is_vr:
        pair_diffs = 0
        valid_pairs = 0
        for d_v, b_v in zip(disp_fps_list, base_fps_list):
            if d_v is None or b_v is None:
                continue
            try:
                df = float(d_v)
                bf = float(b_v)
            except Exception:
                continue
            if df <= 0.0 or bf <= 0.0:
                continue
            valid_pairs += 1
            if abs(df - bf) >= max(2.0, bf * 0.15):
                pair_diffs += 1
        if valid_pairs > 0:
            has_active_frame_gen = (pair_diffs >= max(1, int(valid_pairs * 0.05)))
        else:
            has_active_frame_gen = (fg_mult >= 2)

    has_valid_base_fps = any(v is not None for v in base_fps_list)
    native_only_fps_j = base_fps_j if has_valid_base_fps else disp_fps_j
    if has_active_frame_gen:
        fps_series_ds = (
            f"""{{ label: 'Displayed FPS', data: {disp_fps_j}, borderColor: '#10B981', backgroundColor: 'transparent', borderWidth: 2, tension: 0.2, pointRadius: 0, yAxisID: 'y' }},
                        {{ label: 'Native Base FPS', data: {base_fps_j}, borderColor: '#38BDF8', backgroundColor: 'transparent', borderWidth: 2, tension: 0.2, pointRadius: 0, yAxisID: 'y' }},"""
        )
    else:
        fps_series_ds = (
            f"""{{ label: 'FPS (Native)', data: {native_only_fps_j}, borderColor: '#10B981', backgroundColor: 'transparent', borderWidth: 2, tension: 0.2, pointRadius: 0, yAxisID: 'y' }},"""
        )

    mt_ms_j = json.dumps(chart_data.get("main_thread_ms") or [])
    sim_rate_vals = chart_data.get("sim_rate")
    has_sim_rate = bool(sim_rate_vals)
    sim_rate_j = json.dumps(sim_rate_vals or [])

    vram_vals_j = json.dumps(chart_data.get("vram_vals") or [])
    msfs_vram_vals = chart_data.get("msfs_vram_vals")
    has_msfs_vram = bool(msfs_vram_vals)
    msfs_vram_j = json.dumps(msfs_vram_vals or [])
    msfs_ram_j = json.dumps(chart_data.get("msfs_ram_vals") or [])
    msfs_commit_j = json.dumps(chart_data.get("msfs_commit_vals") or [])
    gpu_temp_j = json.dumps(chart_data.get("gpu_temp_vals") or [])
    cpu_temp_j = json.dumps(chart_data.get("cpu_temp_vals") or [])

    agl_j = json.dumps(chart_data.get("agl_ft") or [])
    tlod_j = json.dumps(chart_data.get("tlod") or [])
    olod_vals = chart_data.get("olod")
    has_olod = bool(olod_vals)
    olod_j = json.dumps(olod_vals or [])
    smart_trig_j = json.dumps(chart_data.get("smart_triggers") or [])
    io_mbps_j = json.dumps(chart_data.get("io_reads_mbps") or [])

    route_title = f"{dep_icao} -> {arr_icao}" if (dep_valid and arr_valid) else (dep_icao if dep_valid else (arr_icao or "FLIGHT"))
    hw_summary_right = f"{settings_count} settings" if settings_count else "Profile"

    sim_rate_ds = (
        f"""{{
            label: 'Simulation Rate (x)',
            data: {sim_rate_j},
            borderColor: '#F59E0B',
            backgroundColor: 'transparent',
            borderWidth: 1.5,
            borderDash: [3, 3],
            tension: 0,
            stepped: true,
            pointRadius: 0,
            yAxisID: 'y'
        }},"""
        if has_sim_rate else ""
    )
    msfs_vram_ds = (
        f"""{{
            label: 'MSFS Dedicated VRAM (MB)',
            data: {msfs_vram_j},
            borderColor: '#10B981',
            backgroundColor: 'transparent',
            borderWidth: 2,
            tension: 0.2,
            pointRadius: 0
        }},"""
        if has_msfs_vram else ""
    )
    olod_ds = (
        f"""{{
            label: 'Objects LOD (OLOD)',
            data: {olod_j},
            borderColor: '#A855F7',
            backgroundColor: 'transparent',
            borderWidth: 2,
            borderDash: [4, 4],
            tension: 0.2,
            yAxisID: 'yLod',
            pointRadius: 0
        }},"""
        if has_olod else ""
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>SceneryX Diagnostic Briefing - {_esc(route_title)} ({_esc(recorded_short)})</title>
    <script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
    <style>
        * {{ box-sizing: border-box; }}
        body {{
            background: #0B1120;
            color: #F1F5F9;
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Inter, sans-serif;
            margin: 0;
            padding: 20px;
            line-height: 1.45;
        }}
        .container {{
            max-width: 1280px;
            width: 100%;
            margin: 0 auto;
            display: flex;
            flex-direction: column;
            gap: 14px;
        }}
        /* SECTION 1: CLEAN 1-LINE HEADER */
        .hdr-bar {{
            background: #0F172A;
            border: 1px solid #1E293B;
            border-radius: 8px;
            padding: 14px 18px;
            display: flex;
            flex-wrap: wrap;
            align-items: center;
            justify-content: space-between;
            gap: 12px;
        }}
        .hdr-left {{
            display: flex;
            flex-direction: column;
            gap: 6px;
        }}
        .hdr-route-row {{
            display: flex;
            align-items: center;
            flex-wrap: wrap;
            gap: 8px;
        }}
        .hdr-route {{
            font-size: 22px;
            font-weight: 900;
            letter-spacing: 0.3px;
            color: #F8FAFC;
        }}
        .ap-pill {{
            display: inline-flex;
            align-items: center;
            padding: 2px 8px;
            border-radius: 4px;
            border: 1px solid #334155;
            font-size: 10.5px;
            font-weight: 800;
            letter-spacing: 0.4px;
            text-transform: uppercase;
            white-space: nowrap;
        }}
        .hdr-sub {{
            font-size: 12.5px;
            color: #94A3B8;
            display: flex;
            align-items: center;
            flex-wrap: wrap;
            gap: 16px;
        }}
        .hdr-sub-ac {{
            color: #E2E8F0;
            font-weight: 700;
        }}
        .hdr-sub-val {{
            color: #CBD5E1;
            font-weight: 600;
        }}
        .hdr-date {{
            font-size: 11.5px;
            color: #64748B;
            font-weight: 600;
            font-variant-numeric: tabular-nums;
            white-space: nowrap;
        }}
        /* SECTION 2: ULTRA-CLEAN 5-PHASE STRIP */
        .phase-grid {{
            display: grid;
            grid-template-columns: repeat(5, minmax(0, 1fr));
            gap: 10px;
        }}
        @media (max-width: 1020px) {{
            .phase-grid {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
        }}
        @media (max-width: 600px) {{
            .phase-grid {{ grid-template-columns: 1fr; }}
        }}
        .phase-card {{
            background: #111827;
            border: 1px solid #1E293B;
            border-radius: 8px;
            padding: 12px 14px;
            display: flex;
            flex-direction: column;
            gap: 8px;
        }}
        .phase-unflown {{
            background: #131C2B;
        }}
        .phase-row-1 {{
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 6px;
        }}
        .phase-title-wrap {{
            display: inline-flex;
            align-items: center;
            gap: 6px;
            min-width: 0;
        }}
        .phase-dot {{
            width: 8px;
            height: 8px;
            border-radius: 50%;
            display: inline-block;
            flex-shrink: 0;
        }}
        .phase-name {{
            font-size: 11px;
            font-weight: 800;
            color: #94A3B8;
            text-transform: uppercase;
            letter-spacing: 0.4px;
            white-space: nowrap;
        }}
        .phase-dur {{
            font-size: 11px;
            font-weight: 600;
            color: #64748B;
            font-variant-numeric: tabular-nums;
            white-space: nowrap;
        }}
        .phase-row-2 {{
            display: flex;
            align-items: baseline;
            flex-wrap: wrap;
            gap: 8px;
        }}
        .phase-fps {{
            font-size: 22px;
            font-weight: 900;
            color: #F8FAFC;
            font-variant-numeric: tabular-nums;
            line-height: 1.1;
        }}
        .phase-fps-unit {{
            font-size: 12px;
            font-weight: 700;
            color: #94A3B8;
        }}
        .phase-low {{
            font-size: 12px;
            font-weight: 600;
            color: #64748B;
            font-variant-numeric: tabular-nums;
        }}
        .phase-fg-tag {{
            font-size: 10.5px;
            font-weight: 700;
            color: #38BDF8;
            font-variant-numeric: tabular-nums;
        }}
        .phase-row-3 {{
            display: flex;
            align-items: center;
            gap: 12px;
            padding-top: 6px;
            border-top: 1px solid #1E293B;
            font-size: 12px;
            font-weight: 700;
            font-variant-numeric: tabular-nums;
        }}
        .phase-sub-item {{
            white-space: nowrap;
        }}
        .phase-unflown-body {{
            font-size: 12px;
            color: #475569;
            padding: 14px 0 6px 0;
            font-weight: 600;
        }}
        /* SECTION 3: MAX 1-2 RAZOR-SHARP DIAGNOSTIC CARDS */
        .verdicts-stack {{
            display: flex;
            flex-direction: column;
            gap: 10px;
        }}
        .verdict-card {{
            background: #0F172A;
            border: 1px solid #1E293B;
            border-radius: 8px;
            padding: 14px 16px;
            display: flex;
            flex-direction: column;
            gap: 8px;
        }}
        .verdict-title-row {{
            display: flex;
            align-items: center;
            gap: 9px;
        }}
        .verdict-dot {{
            width: 9px;
            height: 9px;
            border-radius: 50%;
            flex-shrink: 0;
        }}
        .verdict-headline {{
            font-size: 14px;
            font-weight: 800;
            color: #F8FAFC;
            letter-spacing: 0.15px;
        }}
        .verdict-cause {{
            font-size: 12.5px;
            color: #CBD5E1;
            line-height: 1.45;
        }}
        .verdict-fix {{
            background: #0F172A;
            border: 1px solid #1E293B;
            border-radius: 6px;
            padding: 9px 12px;
            font-size: 12.5px;
            line-height: 1.45;
        }}
        .verdict-fix-lbl {{
            font-weight: 800;
            margin-right: 4px;
        }}
        .verdict-fix-txt {{
            font-weight: 600;
            color: #F1F5F9;
        }}
        /* 3 COLLAPSED ACCORDIONS */
        .acc-stack {{
            display: flex;
            flex-direction: column;
            gap: 8px;
        }}
        details.flat-acc {{
            background: #0F172A;
            border: 1px solid #1E293B;
            border-radius: 8px;
            overflow: hidden;
        }}
        details.flat-acc > summary {{
            list-style: none;
            cursor: pointer;
            user-select: none;
            padding: 12px 16px;
            background: #111827;
            color: #CBD5E1;
            font-size: 11px;
            font-weight: 800;
            letter-spacing: 0.5px;
            text-transform: uppercase;
            display: flex;
            align-items: center;
            justify-content: space-between;
            border-bottom: 1px solid transparent;
        }}
        details.flat-acc[open] > summary {{
            border-bottom-color: #1E293B;
            color: #38BDF8;
        }}
        details.flat-acc > summary::-webkit-details-marker {{ display: none; }}
        details.flat-acc > summary:hover {{
            background: #1E293B;
            color: #F8FAFC;
        }}
        .acc-meta {{
            color: #64748B;
            font-size: 10.5px;
            font-weight: 700;
            text-transform: none;
            letter-spacing: 0.2px;
        }}
        .acc-body {{
            padding: 16px;
            display: flex;
            flex-direction: column;
            gap: 14px;
        }}
        .radar-row {{
            display: flex;
            align-items: center;
            flex-wrap: wrap;
            gap: 6px;
        }}
        .radar-k {{
            font-size: 10px;
            font-weight: 800;
            text-transform: uppercase;
            letter-spacing: 0.5px;
            color: #64748B;
            min-width: 145px;
        }}
        .radar-chip {{
            display: inline-flex;
            align-items: center;
            padding: 3px 9px;
            border-radius: 4px;
            border: 1px solid #1E293B;
            font-size: 11.5px;
            font-weight: 600;
        }}
        .tag-pill {{
            display: inline-flex;
            align-items: center;
            padding: 2px 7px;
            border-radius: 4px;
            font-size: 10px;
            font-weight: 800;
            text-transform: uppercase;
            letter-spacing: 0.4px;
            border: 1px solid #334155;
            white-space: nowrap;
        }}
        .hw-grid {{
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
            gap: 10px;
        }}
        .hw-card {{
            background: #0B1120;
            border: 1px solid #1E293B;
            border-radius: 6px;
            padding: 12px 14px;
        }}
        .hw-card-title {{
            font-size: 10px;
            font-weight: 800;
            text-transform: uppercase;
            letter-spacing: 0.6px;
            color: #64748B;
            margin-bottom: 6px;
        }}
        .hw-card-val {{
            font-size: 20px;
            font-weight: 900;
            font-variant-numeric: tabular-nums;
        }}
        .hw-card-sub {{
            font-size: 11px;
            color: #94A3B8;
            margin-top: 4px;
        }}
        .chart-box {{
            background: #0B1120;
            border: 1px solid #1E293B;
            border-radius: 8px;
            padding: 14px 16px;
        }}
        .chart-title {{
            font-size: 12px;
            font-weight: 800;
            text-transform: uppercase;
            letter-spacing: 0.5px;
            color: #F8FAFC;
            margin-bottom: 12px;
            display: flex;
            align-items: center;
            justify-content: space-between;
        }}
        .btn-flat {{
            background: #111827;
            color: #94A3B8;
            border: 1px solid #334155;
            border-radius: 4px;
            padding: 3px 9px;
            font-size: 10px;
            font-weight: 700;
            cursor: pointer;
            text-transform: uppercase;
        }}
        .btn-flat:hover {{
            background: #1E293B;
            color: #F8FAFC;
        }}
        .chart-flex-wrapper {{
            display: flex;
            flex-direction: row;
            gap: 16px;
            align-items: stretch;
        }}
        @media (max-width: 900px) {{
            .chart-flex-wrapper {{ flex-direction: column; }}
            .chart-legend-sidebar {{ width: 100% !important; flex-direction: row !important; flex-wrap: wrap; }}
        }}
        .chart-legend-sidebar {{
            width: 230px;
            flex-shrink: 0;
            display: flex;
            flex-direction: column;
            justify-content: center;
            gap: 6px;
            user-select: none;
        }}
        .legend-check-item {{
            display: flex;
            align-items: center;
            gap: 8px;
            padding: 6px 10px;
            border-radius: 6px;
            background: #0F172A;
            border: 1px solid #1E293B;
            font-size: 11px;
            color: #CBD5E1;
            font-weight: 600;
            cursor: pointer;
        }}
        .legend-check-item:hover {{
            background: #1E293B;
            color: #F8FAFC;
            border-color: #334155;
        }}
        .legend-color-dot {{
            width: 9px;
            height: 9px;
            border-radius: 2px;
            flex-shrink: 0;
        }}
        .flat-table {{
            width: 100%;
            border-collapse: collapse;
            text-align: left;
            font-size: 12px;
        }}
        .flat-table th {{
            padding: 8px 10px;
            color: #64748B;
            font-size: 10px;
            font-weight: 800;
            text-transform: uppercase;
            border-bottom: 1px solid #1E293B;
            background: #0F172A;
        }}
        .flat-table td {{
            padding: 7px 10px;
            border-bottom: 1px solid #1E293B;
        }}
        .footer-src {{
            text-align: center;
            color: #475569;
            font-size: 11px;
            padding: 2px 0 6px 0;
        }}
    </style>
</head>
<body>
    <div class="container">
        <!-- SECTION 1: CLEAN 1-LINE HEADER -->
        <div class="hdr-bar" id="block-1-header">
            <div class="hdr-left">
                <div class="hdr-route-row">
                    <span class="hdr-route">{_esc(route_title)}</span>
                    {"".join(airport_pills)}
                </div>
                <div class="hdr-sub">
                    <span class="hdr-sub-ac">{_esc(ac_model)}</span>
                    <span class="hdr-sub-val">{_esc(dur_compact)}</span>
                    <span class="hdr-sub-val">{_esc(mode_sub_txt)}</span>
                    <span style="color:{iso_col}; font-weight:700;">{_esc(iso_txt)}</span>
                </div>
            </div>
            <div class="hdr-date">{_esc(recorded_short)}</div>
        </div>

        <!-- SECTION 2: ULTRA-CLEAN 5-PHASE STRIP -->
        <div id="block-2-phases">
            <div class="phase-grid">
                {"".join(phase_cards_html)}
            </div>
        </div>

        <!-- SECTION 3: MAX 1 OR 2 RAZOR-SHARP DIAGNOSTIC CARDS -->
        <div id="block-3-verdicts">
            <div class="verdicts-stack">
                {"".join(verdict_cards_html)}
            </div>
        </div>

        <!-- 3 COLLAPSED ACCORDIONS (ALL CLOSED BY DEFAULT) -->
        <div class="acc-stack">
            <!-- ACCORDION 1: ACTIVE ADD-ONS, COMPANIONS & NEARBY SCENERY -->
            <details class="flat-acc" id="sec-addons">
                <summary>
                    <span id="sec-addons-lbl">[ + ] ACTIVE ADD-ONS, COMPANIONS &amp; NEARBY SCENERY</span>
                    <span class="acc-meta">{_esc(addon_summary_right)}</span>
                </summary>
                <div class="acc-body">
                    <div class="radar-row">
                        <span class="radar-k">COMPANION APPS</span>
                        {"".join(comp_pills)}
                    </div>
                    <div class="radar-row">
                        <span class="radar-k">COMMUNITY MODS</span>
                        {"".join(mod_pills)}
                    </div>
                    <div class="radar-row">
                        <span class="radar-k">NEARBY SCENERY (&lt;= 35 NM)</span>
                        {"".join(nearby_pills)}
                    </div>
                </div>
            </details>

            <!-- ACCORDION 2: TELEMETRY CHARTS (FPS, VRAM, LOD & I/O) -->
            <details class="flat-acc" id="sec-charts">
                <summary>
                    <span id="sec-charts-lbl">[ + ] TELEMETRY CHARTS (FPS, VRAM, LOD &amp; I/O)</span>
                    <span class="acc-meta">4 charts</span>
                </summary>
                <div class="acc-body">
                    <div class="chart-box">
                        <div class="chart-title">
                            <span>1. Smoothness &amp; Latency</span>
                            <button type="button" class="btn-flat" onclick="window.chartInstances['fpsChart'] && window.chartInstances['fpsChart'].resetZoom()">RESET ZOOM</button>
                        </div>
                        <div class="chart-flex-wrapper">
                            <div id="html-legend-0" class="chart-legend-sidebar"></div>
                            <div style="flex:1; height:300px; position:relative;"><canvas id="fpsChart"></canvas></div>
                        </div>
                    </div>

                    <div class="chart-box">
                        <div class="chart-title">
                            <span>2. Memory &amp; Thermals</span>
                            <button type="button" class="btn-flat" onclick="window.chartInstances['perfChart'] && window.chartInstances['perfChart'].resetZoom()">RESET ZOOM</button>
                        </div>
                        <div class="chart-flex-wrapper">
                            <div id="html-legend-1" class="chart-legend-sidebar"></div>
                            <div style="flex:1; height:300px; position:relative;"><canvas id="perfChart"></canvas></div>
                        </div>
                    </div>

                    <div class="chart-box">
                        <div class="chart-title">
                            <span>3. Flight Profile &amp; LOD Dynamics</span>
                            <button type="button" class="btn-flat" onclick="window.chartInstances['lodChart'] && window.chartInstances['lodChart'].resetZoom()">RESET ZOOM</button>
                        </div>
                        <div class="chart-flex-wrapper">
                            <div id="html-legend-2" class="chart-legend-sidebar"></div>
                            <div style="flex:1; height:280px; position:relative;"><canvas id="lodChart"></canvas></div>
                        </div>
                    </div>

                    <div class="chart-box">
                        <div class="chart-title">
                            <span>4. Streaming &amp; Rolling Cache I/O</span>
                            <button type="button" class="btn-flat" onclick="window.chartInstances['ioChart'] && window.chartInstances['ioChart'].resetZoom()">RESET ZOOM</button>
                        </div>
                        <div class="chart-flex-wrapper">
                            <div id="html-legend-3" class="chart-legend-sidebar"></div>
                            <div style="flex:1; height:240px; position:relative;"><canvas id="ioChart"></canvas></div>
                        </div>
                    </div>
                </div>
            </details>

            <!-- ACCORDION 3: HARDWARE SUMMARY & MSFS GRAPHICS PROFILE -->
            <details class="flat-acc" id="sec-hw-settings">
                <summary>
                    <span id="sec-hw-lbl">[ + ] HARDWARE SUMMARY &amp; MSFS GRAPHICS PROFILE</span>
                    <span class="acc-meta">{_esc(hw_summary_right)}</span>
                </summary>
                <div class="acc-body">
                    <div class="hw-grid">
                        {"".join(hw_cards_html)}
                    </div>
                    {phase_detail_table}
                    {settings_html}
                    {events_html}
                    {sl_log_html}
                </div>
            </details>
        </div>

        <div class="footer-src">
            SceneryX 2.0 Diagnostic Briefing ({_esc(a2.get("schema_version", "16B.1"))})
        </div>
    </div>

    <script>
        const times = {times_j};
        const vrIntervals = {vr_iv_j};
        const pauseIntervals = {pause_iv_j};
        const chartEvents = {events_j};
        const phaseBoundaries = {phase_bounds_j};

        window.chartInstances = {{}};
        window.toggleHtmlDataset = function(canvasId, idx, visible) {{
            const chart = window.chartInstances[canvasId];
            if (!chart) return;
            chart.setDatasetVisibility(idx, visible);
            chart.update();
        }};

        function buildHtmlChartLegend(chart, elId, canvasId) {{
            const container = document.getElementById(elId);
            if (!container || !chart) return;
            container.innerHTML = '';
            chart.data.datasets.forEach(function(ds, idx) {{
                const color = ds.borderColor || ds.backgroundColor || '#38BDF8';
                const label = document.createElement('label');
                label.className = 'legend-check-item';

                const cb = document.createElement('input');
                cb.type = 'checkbox';
                cb.checked = chart.isDatasetVisible(idx);
                cb.style.cssText = 'accent-color:#38BDF8; cursor:pointer; width:14px; height:14px; margin:0; flex-shrink:0;';
                cb.addEventListener('change', function() {{
                    window.toggleHtmlDataset(canvasId, idx, this.checked);
                }});

                const dot = document.createElement('span');
                dot.className = 'legend-color-dot';
                dot.style.backgroundColor = color;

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

            chart.resetZoom = function() {{
                chart.options.scales.x.min = 0;
                chart.options.scales.x.max = maxIdx;
                chart.update('none');
            }};
            canvas.ondblclick = function() {{ chart.resetZoom(); }};

            canvas.addEventListener('wheel', function(e) {{
                const area = chart.chartArea;
                if (!area) return;
                const rect = canvas.getBoundingClientRect();
                const mx = e.clientX - rect.left;
                const my = e.clientY - rect.top;
                if (mx < area.left || mx > area.right || my < area.top || my > area.bottom) return;
                e.preventDefault();
                e.stopPropagation();

                const zoomIn = e.deltaY < 0;
                const b = getBounds();
                if (zoomIn && b.span <= MIN_SPAN) return;
                if (!zoomIn && b.min <= 0 && b.max >= maxIdx) return;

                const ratio = Math.max(0, Math.min(1, (mx - area.left) / Math.max(1, area.right - area.left)));
                const center = b.min + ratio * b.span;
                const factor = zoomIn ? 0.78 : 1.28;
                const newSpan = Math.max(MIN_SPAN, Math.min(maxIdx, Math.round(b.span * factor)));
                let nMin = Math.round(center - ratio * newSpan);
                let nMax = nMin + newSpan;
                if (nMin < 0) {{ nMin = 0; nMax = newSpan; }}
                if (nMax > maxIdx) {{ nMax = maxIdx; nMin = Math.max(0, maxIdx - newSpan); }}
                chart.options.scales.x.min = nMin;
                chart.options.scales.x.max = nMax;
                chart.update('none');
            }}, {{ passive: false }});

            canvas.addEventListener('mousedown', function(e) {{
                const area = chart.chartArea;
                if (!area) return;
                const b = getBounds();
                if (b.span >= maxIdx) return;
                isDragging = true;
                dragStartX = e.clientX;
                dragStartMin = b.min;
                dragStartMax = b.max;
                canvas.style.cursor = 'grabbing';
            }});
            window.addEventListener('mousemove', function(e) {{
                if (!isDragging) return;
                const area = chart.chartArea;
                if (!area) return;
                const dx = e.clientX - dragStartX;
                const span = dragStartMax - dragStartMin;
                const shift = Math.round((-dx / Math.max(1, area.right - area.left)) * span);
                let nMin = dragStartMin + shift;
                let nMax = dragStartMax + shift;
                if (nMin < 0) {{ nMin = 0; nMax = span; }}
                if (nMax > maxIdx) {{ nMax = maxIdx; nMin = Math.max(0, maxIdx - span); }}
                chart.options.scales.x.min = nMin;
                chart.options.scales.x.max = nMax;
                chart.update('none');
            }});
            window.addEventListener('mouseup', function() {{
                if (isDragging) {{
                    isDragging = false;
                    canvas.style.cursor = 'default';
                }}
            }});
        }}

        let chartsInitialized = false;
        function initAllTelemetryCharts() {{
            if (chartsInitialized || typeof Chart === 'undefined') return;
            chartsInitialized = true;

            const flightAnnotationsPlugin = {{
                id: 'flightAnnotations',
                beforeDraw(chart) {{
                    const {{ ctx, chartArea, scales }} = chart;
                    if (!chartArea || !scales.x) return;
                    const {{ top, bottom, left, right }} = chartArea;
                    const x = scales.x;

                    vrIntervals.forEach(function(iv) {{
                        const sx = Math.max(left, x.getPixelForValue(iv.startIdx));
                        const ex = Math.min(right, x.getPixelForValue(iv.endIdx));
                        if (ex > sx) {{
                            ctx.save();
                            ctx.fillStyle = '#0C1E33';
                            ctx.fillRect(sx, top, ex - sx, bottom - top);
                            ctx.restore();
                        }}
                    }});
                    pauseIntervals.forEach(function(iv) {{
                        const sx = Math.max(left, x.getPixelForValue(iv.startIdx));
                        const ex = Math.min(right, x.getPixelForValue(iv.endIdx));
                        if (ex > sx) {{
                            ctx.save();
                            ctx.fillStyle = '#2A220A';
                            ctx.fillRect(sx, top, ex - sx, bottom - top);
                            ctx.restore();
                        }}
                    }});
                }},
                afterDraw(chart) {{
                    const {{ ctx, chartArea, scales }} = chart;
                    if (!chartArea || !scales.x) return;
                    const {{ top, bottom, left, right }} = chartArea;
                    const x = scales.x;

                    phaseBoundaries.forEach(function(pb) {{
                        const px = x.getPixelForValue(pb.idx);
                        if (px >= left && px <= right) {{
                            ctx.save();
                            ctx.beginPath();
                            ctx.setLineDash([5, 3]);
                            ctx.strokeStyle = pb.color || '#64748B';
                            ctx.lineWidth = 1.5;
                            ctx.moveTo(px, top);
                            ctx.lineTo(px, bottom);
                            ctx.stroke();

                            ctx.setLineDash([]);
                            ctx.font = 'bold 9px sans-serif';
                            const tw = ctx.measureText(pb.label).width;
                            const bw = tw + 8;
                            const bx = Math.min(right - bw, Math.max(left, px + 3));
                            const by = bottom - 18;
                            ctx.fillStyle = '#0F172A';
                            ctx.fillRect(bx, by, bw, 15);
                            ctx.strokeStyle = pb.color || '#64748B';
                            ctx.lineWidth = 1;
                            ctx.strokeRect(bx, by, bw, 15);
                            ctx.fillStyle = '#F8FAFC';
                            ctx.fillText(pb.label, bx + 4, by + 11);
                            ctx.restore();
                        }}
                    }});

                    chartEvents.forEach(function(ev) {{
                        if (ev.idx === undefined || ev.idx < 0) return;
                        const px = x.getPixelForValue(ev.idx);
                        if (px >= left && px <= right) {{
                            ctx.save();
                            ctx.beginPath();
                            ctx.setLineDash([3, 3]);
                            ctx.strokeStyle = ev.color || '#94A3B8';
                            ctx.lineWidth = 1;
                            ctx.moveTo(px, top);
                            ctx.lineTo(px, bottom);
                            ctx.stroke();

                            ctx.setLineDash([]);
                            ctx.font = 'bold 9px sans-serif';
                            const tw = ctx.measureText(ev.label).width;
                            const bw = tw + 8;
                            const bx = Math.min(right - bw, Math.max(left, px - bw / 2));
                            const by = top + 3;
                            ctx.fillStyle = '#0F172A';
                            ctx.fillRect(bx, by, bw, 15);
                            ctx.strokeStyle = ev.color || '#334155';
                            ctx.lineWidth = 1;
                            ctx.strokeRect(bx, by, bw, 15);
                            ctx.fillStyle = '#F8FAFC';
                            ctx.fillText(ev.label, bx + 4, by + 11);
                            ctx.restore();
                        }}
                    }});
                }}
            }};
            Chart.register(flightAnnotationsPlugin);

            const commonChartPlugins = {{
                legend: {{ display: false }},
                tooltip: {{
                    enabled: true,
                    mode: 'index',
                    intersect: false,
                    backgroundColor: '#0F172A',
                    borderColor: '#334155',
                    borderWidth: 1,
                    titleFont: {{ family: 'system-ui, -apple-system, sans-serif', size: 11, weight: 'bold' }},
                    bodyFont: {{ family: 'system-ui, -apple-system, sans-serif', size: 10 }}
                }}
            }};

            const gridOpt = {{ color: '#1E293B' }};

            // 1. FPS & MainThread Chart
            const chartFps = new Chart(document.getElementById('fpsChart').getContext('2d'), {{
                type: 'line',
                data: {{
                    labels: times,
                    datasets: [
                        {fps_series_ds}
                        {{ label: 'Derived Frame Time (ms)', data: {mt_ms_j}, borderColor: '#F59E0B', backgroundColor: 'transparent', borderWidth: 1.8, tension: 0.2, pointRadius: 0, yAxisID: 'y1' }},
                        {sim_rate_ds}
                    ]
                }},
                options: {{
                    responsive: true,
                    maintainAspectRatio: false,
                    scales: {{
                        x: {{ title: {{ display: true, text: 'Elapsed Time', color: '#94A3B8' }}, grid: gridOpt, ticks: {{ color: '#94A3B8', maxTicksLimit: 12 }} }},
                        y: {{ type: 'linear', position: 'left', title: {{ display: true, text: 'FPS', color: '#10B981' }}, grid: gridOpt, ticks: {{ color: '#10B981' }} }},
                        y1: {{ type: 'linear', position: 'right', title: {{ display: true, text: 'Frame Time (ms)', color: '#F59E0B' }}, grid: {{ drawOnChartArea: false }}, ticks: {{ color: '#F59E0B' }} }}
                    }},
                    interaction: {{ mode: 'index', intersect: false }},
                    plugins: commonChartPlugins
                }}
            }});
            attachSmartHtmlChartZoomAndPan(chartFps, times.length);
            window.chartInstances['fpsChart'] = chartFps;
            buildHtmlChartLegend(chartFps, 'html-legend-0', 'fpsChart');

            // 2. Memory & Thermals Chart
            const chartPerf = new Chart(document.getElementById('perfChart').getContext('2d'), {{
                type: 'line',
                data: {{
                    labels: times,
                    datasets: [
                        {{ label: 'Rig VRAM Total (MB)', data: {vram_vals_j}, borderColor: '#38BDF8', backgroundColor: 'transparent', borderWidth: 2, tension: 0.2, pointRadius: 0 }},
                        {msfs_vram_ds}
                        {{ label: 'MSFS Physical RAM (MB)', data: {msfs_ram_j}, borderColor: '#C084FC', backgroundColor: 'transparent', borderWidth: 1.8, tension: 0.2, pointRadius: 0 }},
                        {{ label: 'MSFS Committed RAM (MB)', data: {msfs_commit_j}, borderColor: '#FB923C', backgroundColor: 'transparent', borderWidth: 1.5, borderDash: [4, 4], tension: 0.2, pointRadius: 0 }},
                        {{ label: 'GPU Temperature (C)', data: {gpu_temp_j}, borderColor: '#EF4444', backgroundColor: 'transparent', borderWidth: 2, tension: 0.2, pointRadius: 0, yAxisID: 'y1' }},
                        {{ label: 'CPU Temperature (C)', data: {cpu_temp_j}, borderColor: '#F97316', backgroundColor: 'transparent', borderWidth: 1.8, borderDash: [4, 4], tension: 0.2, pointRadius: 0, yAxisID: 'y1' }}
                    ]
                }},
                options: {{
                    responsive: true,
                    maintainAspectRatio: false,
                    scales: {{
                        x: {{ title: {{ display: true, text: 'Elapsed Time', color: '#94A3B8' }}, grid: gridOpt, ticks: {{ color: '#94A3B8', maxTicksLimit: 12 }} }},
                        y: {{ title: {{ display: true, text: 'Memory (MB)', color: '#94A3B8' }}, grid: gridOpt, ticks: {{ color: '#94A3B8' }} }},
                        y1: {{ type: 'linear', position: 'right', title: {{ display: true, text: 'Temperature (C)', color: '#EF4444' }}, grid: {{ drawOnChartArea: false }}, ticks: {{ color: '#EF4444' }}, min: 20, max: 105 }}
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
                        {{ label: 'AGL Altitude (ft)', data: {agl_j}, borderColor: '#06B6D4', backgroundColor: 'transparent', borderWidth: 2, tension: 0.2, yAxisID: 'yAlt', pointRadius: 0 }},
                        {{ label: 'Terrain LOD (TLOD)', data: {tlod_j}, borderColor: '#EC4899', backgroundColor: 'transparent', borderWidth: 2, tension: 0.2, yAxisID: 'yLod', pointRadius: 0 }},
                        {olod_ds}
                        {{ label: 'Smart LOD Trigger', data: {smart_trig_j}, borderColor: '#38BDF8', backgroundColor: '#38BDF8', pointBackgroundColor: '#FFFFFF', pointBorderColor: '#38BDF8', pointBorderWidth: 2, pointRadius: 5, showLine: false, yAxisID: 'yLod' }}
                    ]
                }},
                options: {{
                    responsive: true,
                    maintainAspectRatio: false,
                    scales: {{
                        x: {{ title: {{ display: true, text: 'Elapsed Time', color: '#94A3B8' }}, grid: gridOpt, ticks: {{ color: '#94A3B8', maxTicksLimit: 12 }} }},
                        yAlt: {{ type: 'linear', position: 'left', title: {{ display: true, text: 'AGL Altitude (ft)', color: '#06B6D4' }}, grid: gridOpt, ticks: {{ color: '#06B6D4' }} }},
                        yLod: {{ type: 'linear', position: 'right', title: {{ display: true, text: 'LOD (TLOD / OLOD)', color: '#EC4899' }}, grid: {{ drawOnChartArea: false }}, ticks: {{ color: '#EC4899' }} }}
                    }},
                    interaction: {{ mode: 'index', intersect: false }},
                    plugins: commonChartPlugins
                }}
            }});
            attachSmartHtmlChartZoomAndPan(chartLod, times.length);
            window.chartInstances['lodChart'] = chartLod;
            buildHtmlChartLegend(chartLod, 'html-legend-2', 'lodChart');

            // 4. Streaming & Rolling Cache I/O Chart
            const chartIo = new Chart(document.getElementById('ioChart').getContext('2d'), {{
                type: 'line',
                data: {{
                    labels: times,
                    datasets: [
                        {{ label: 'Cache / Disk Read Speed (Mbps)', data: {io_mbps_j}, borderColor: '#3B82F6', backgroundColor: 'transparent', borderWidth: 1.8, tension: 0.1, pointRadius: 0 }}
                    ]
                }},
                options: {{
                    responsive: true,
                    maintainAspectRatio: false,
                    scales: {{
                        x: {{ title: {{ display: true, text: 'Elapsed Time', color: '#94A3B8' }}, grid: gridOpt, ticks: {{ color: '#94A3B8', maxTicksLimit: 12 }} }},
                        y: {{ title: {{ display: true, text: 'Mbps', color: '#3B82F6' }}, grid: gridOpt, ticks: {{ color: '#3B82F6' }} }}
                    }},
                    interaction: {{ mode: 'index', intersect: false }},
                    plugins: commonChartPlugins
                }}
            }});
            attachSmartHtmlChartZoomAndPan(chartIo, times.length);
            window.chartInstances['ioChart'] = chartIo;
            buildHtmlChartLegend(chartIo, 'html-legend-3', 'ioChart');
        }}

        // Accordion toggle label updates & lazy Chart.js initialization on first expand
        function wireAccordionToggle(detId, lblId, onOpen) {{
            const det = document.getElementById(detId);
            const lbl = document.getElementById(lblId);
            if (!det) return;
            det.addEventListener('toggle', function() {{
                if (lbl) {{
                    lbl.textContent = lbl.textContent.replace(/^\\[ [+-] \\]/, det.open ? '[ - ]' : '[ + ]');
                }}
                if (det.open && typeof onOpen === 'function') {{
                    onOpen();
                }}
            }});
        }}
        wireAccordionToggle('sec-addons', 'sec-addons-lbl');
        wireAccordionToggle('sec-charts', 'sec-charts-lbl', function() {{
            initAllTelemetryCharts();
            setTimeout(function() {{
                Object.values(window.chartInstances).forEach(function(ch) {{
                    try {{ ch.resize(); }} catch (e) {{}}
                }});
            }}, 30);
        }});
        wireAccordionToggle('sec-hw-settings', 'sec-hw-lbl');
    </script>
</body>
</html>
"""


# ============================================================================
# STEP B | RETROACTIVE .CSV -> .HTML BATCH UPGRADER
# ============================================================================

def _is_sceneryx_benchmark_csv(csv_path: str) -> bool:
    """Distinguishes real SceneryX Report_*.csv logs from third-party CSVs (e.g. HWiNFO dumps)."""
    try:
        with open(csv_path, "r", encoding="utf-8", errors="ignore") as f:
            header = f.readline().strip().lower()
        return ("elapsed_sec" in header) and ("base_fps" in header or "vram_used_mb" in header)
    except Exception:
        return False


def _extract_legacy_html_hints(html_path: str) -> Dict[str, Any]:
    """Extracts preserved duration/mode/route/VR hints from a legacy HTML file if companion .json is absent."""
    hints: Dict[str, Any] = {}
    if not html_path or not os.path.isfile(html_path):
        return hints
    try:
        with open(html_path, "r", encoding="utf-8", errors="ignore") as f:
            txt = f.read(160000)
        if "VR HEADSET" in txt or "VR | CAP" in txt:
            hints["has_vr"] = True
        m_mode = re.search(r"Flight Mode</div>\s*<div[^>]*>(.*?)</div>", txt, re.I)
        if m_mode:
            hints["mode_display"] = re.sub(r"<[^>]+>", "", m_mode.group(1)).strip()
        m_dur = re.search(r"Monitoring Time</div>\s*<div[^>]*>(.*?)</div>", txt, re.I)
        if m_dur:
            hints["duration"] = re.sub(r"<[^>]+>", "", m_dur.group(1)).strip()
    except Exception:
        pass
    return hints


def upgrade_single_benchmark_csv(
    csv_path: str,
    create_legacy_backup: bool = True,
    db_path: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Retroactively upgrades a single SceneryX `Report_*.csv` into the 16C 4-Block Flat Matte HTML report,
    preserving companion `.json` / `_meta.json` / `.html` metadata and original CSV mtime,
    and recording the flight into SQLite `telemetry_runs`.
    """
    import flight_perf_tracker as fpt

    if not os.path.isfile(csv_path):
        return {"status": "skipped", "reason": "file_not_found", "csv_path": csv_path}
    if not _is_sceneryx_benchmark_csv(csv_path):
        return {"status": "skipped", "reason": "not_sceneryx_csv", "csv_path": csv_path}

    stem = os.path.splitext(csv_path)[0]
    html_path = stem + ".html"
    json_path = stem + ".json"
    csv_stat = os.stat(csv_path)

    # Load full samples for chart generation + stream_stats
    samples, stream_stats = fpt._load_samples_from_csv(csv_path)
    if not samples:
        return {"status": "skipped", "reason": "empty_csv", "csv_path": csv_path}

    # Build session_info preserving all saved metadata from companion .json, _meta.json, and legacy .html
    raw_csv_samples, csv_meta = benchmark_analyzer.load_csv_samples_for_analysis(csv_path)
    session_info: Dict[str, Any] = {}

    if os.path.isfile(json_path):
        try:
            with open(json_path, "r", encoding="utf-8", errors="ignore") as jf:
                j_data = json.load(jf)
            if isinstance(j_data, dict) and isinstance(j_data.get("session_info"), dict):
                session_info.update(j_data["session_info"])
        except Exception:
            pass

    legacy_hints = _extract_legacy_html_hints(html_path)
    meta_sidecar = telemetry_radar.load_report_meta_sidecar(csv_path)

    # Fill missing fields from filename / CSV metadata / legacy HTML + 16E 4-tier UNKNOWN resolver
    dep_raw = str(session_info.get("dep") or csv_meta.get("dep") or "DEP").upper()
    arr_raw = str(session_info.get("arr") or csv_meta.get("arr") or "ARR").upper()
    ac = str(session_info.get("aircraft") or csv_meta.get("aircraft") or "MSFS Aircraft")
    ac_info = fpt.resolve_aircraft_info(ac)

    m_ts = re.search(r"(\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2})", os.path.basename(csv_path))
    ts_str = session_info.get("start_time") or (m_ts.group(1) if m_ts else datetime.fromtimestamp(csv_stat.st_mtime).strftime("%Y-%m-%d_%H-%M-%S"))
    max_el = float((stream_stats or {}).get("total_elapsed_sec") or (samples[-1].get("elapsed") if samples else 0.0) or 0.0)

    session_info.setdefault("aircraft", ac)
    session_info.setdefault("aircraft_model", ac_info["model"])
    session_info.setdefault("aircraft_developer", ac_info["developer"])
    session_info.setdefault("start_time", ts_str)
    session_info.setdefault("duration", legacy_hints.get("duration") or fpt.format_time_delta(round(max_el, 1)))
    session_info.setdefault("mode_str", csv_meta.get("mode_str") or "BASELINE STANDARD (All sceneries active)")
    session_info.setdefault("mode_display", legacy_hints.get("mode_display") or session_info["mode_str"])
    session_info.setdefault("has_vr", bool(csv_meta.get("has_vr") or legacy_hints.get("has_vr") or any(s.get("is_vr") for s in samples)))
    session_info["stream_stats"] = stream_stats

    dep, arr, res_src = benchmark_analyzer.resolve_missing_route_icaos(
        dep=dep_raw,
        arr=arr_raw,
        samples=raw_csv_samples,
        csv_path=csv_path,
        session_info=session_info,
        allow_live_dispatch=False,
    )
    if dep and dep != "UNKNOWN":
        session_info["dep"] = dep
    else:
        session_info.setdefault("dep", dep_raw)
        dep = session_info["dep"]
    if arr and arr != "UNKNOWN":
        session_info["arr"] = arr
    else:
        session_info.setdefault("arr", arr_raw)
        arr = session_info["arr"]
    if res_src and res_src not in ("existing", "unresolved"):
        session_info["route_resolution_source"] = res_src

    if not session_info.get("route_display") or "unknown" in str(session_info.get("route_display") or "").lower():
        dn = fpt.get_airport_city_name(dep, None if str(session_info.get("dep_name") or "").lower() == "unknown" else session_info.get("dep_name"))
        an = fpt.get_airport_city_name(arr, None if str(session_info.get("arr_name") or "").lower() == "unknown" else session_info.get("arr_name"))
        session_info["dep_name"] = dn
        session_info["arr_name"] = an
        df = fpt.format_airport_route_item(dep, dn)
        af = fpt.format_airport_route_item(arr, an)
        session_info["route_display"] = f"{df} - {af}" if arr not in ("ARR", "UNKNOWN") else df

    if meta_sidecar.get("external_companions") and not session_info.get("external_companions"):
        session_info["external_companions"] = meta_sidecar["external_companions"]
    if meta_sidecar.get("active_heavy_community_mods") and not session_info.get("active_heavy_community_mods"):
        session_info["active_heavy_community_mods"] = meta_sidecar["active_heavy_community_mods"]

    # Create a one-time .legacy.bak backup of pre-16C HTML before overwriting
    if create_legacy_backup and os.path.isfile(html_path):
        bak_path = html_path + ".legacy.bak"
        if not os.path.exists(bak_path):
            try:
                with open(html_path, "r", encoding="utf-8", errors="ignore") as hf:
                    head_snip = hf.read(4096)
                if "block-2-phases" not in head_snip:
                    shutil.copy2(html_path, bak_path)
            except Exception:
                pass

    # Compute exact 16A+16B analysis on full un-decimated CSV samples
    analysis_v2 = benchmark_analyzer.analyze_flight_benchmark(
        samples=raw_csv_samples,
        session_info=session_info,
        csv_path=csv_path,
        external_companions=session_info.get("external_companions"),
        active_heavy_mods=session_info.get("active_heavy_community_mods"),
        db_path=db_path,
    )

    out_html = fpt.generate_html_report(
        csv_path,
        session_info,
        samples,
        precomputed_analysis_v2=analysis_v2,
        db_path=db_path,
    )
    if not out_html or not os.path.isfile(out_html):
        return {"status": "error", "reason": "generate_failed", "csv_path": csv_path}

    # Preserve original flight recording timestamp so reports remain in true chronological order
    try:
        os.utime(out_html, (csv_stat.st_atime, csv_stat.st_mtime))
    except Exception:
        pass

    return {
        "status": "upgraded",
        "csv_path": csv_path,
        "html_path": out_html,
        "dep": dep,
        "arr": arr,
        "verdict_count": len(analysis_v2.get("verdicts") or []),
        "present_phases": analysis_v2.get("present_phase_count", 0),
    }


def upgrade_all_existing_benchmarks(
    target_dirs: Optional[Sequence[str]] = None,
    create_legacy_backup: bool = True,
    db_path: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Batch-upgrades every SceneryX `Report_*.csv` across target benchmark directories
    (defaults to both %APPDATA%/SceneryX/benchmarks and local workspace `benchmarks/` if present).
    """
    import flight_perf_tracker as fpt

    dirs_to_scan: List[str] = []
    seen_dirs = set()
    if target_dirs is not None:
        raw_dirs = list(target_dirs)
    else:
        raw_dirs = [fpt.get_benchmarks_directory()]
        local_dev_bench = os.path.join(os.path.dirname(os.path.abspath(__file__)), "benchmarks")
        if os.path.isdir(local_dev_bench):
            raw_dirs.append(local_dev_bench)

    for d in raw_dirs:
        if not d or not os.path.isdir(d):
            continue
        nd = os.path.normcase(os.path.abspath(d))
        if nd not in seen_dirs:
            seen_dirs.add(nd)
            dirs_to_scan.append(os.path.abspath(d))

    upgraded: List[Dict[str, Any]] = []
    skipped: List[Dict[str, Any]] = []
    errors: List[Dict[str, Any]] = []
    by_dir: Dict[str, int] = {}

    # Live-flight safety guard: detect any active blackbox checkpoint CSV so we NEVER disturb an in-progress flight
    active_live_csvs = set()
    try:
        bb_path = os.path.join(os.environ.get("APPDATA", ""), "SceneryX", "blackbox_session.json")
        if os.path.isfile(bb_path):
            with open(bb_path, "r", encoding="utf-8", errors="ignore") as bbf:
                bb = json.load(bbf)
            if isinstance(bb, dict) and bb.get("csv_path"):
                active_live_csvs.add(os.path.normcase(os.path.abspath(str(bb["csv_path"]))))
    except Exception:
        pass
    now_ts = datetime.now().timestamp()

    for bdir in dirs_to_scan:
        by_dir[bdir] = 0
        try:
            entries = sorted(os.listdir(bdir))
        except Exception:
            continue
        for fname in entries:
            if not (fname.lower().startswith("report_") and fname.lower().endswith(".csv")):
                continue
            csv_p = os.path.join(bdir, fname)
            norm_csv_p = os.path.normcase(os.path.abspath(csv_p))
            try:
                csv_age_s = now_ts - os.path.getmtime(csv_p)
            except Exception:
                csv_age_s = 9999.0
            if norm_csv_p in active_live_csvs or csv_age_s < 180.0:
                skipped.append({"status": "skipped", "reason": "active_live_recording", "csv_path": csv_p})
                continue
            try:
                res = upgrade_single_benchmark_csv(
                    csv_p,
                    create_legacy_backup=create_legacy_backup,
                    db_path=db_path,
                )
                if res.get("status") == "upgraded":
                    upgraded.append(res)
                    by_dir[bdir] += 1
                elif res.get("status") == "skipped":
                    skipped.append(res)
                else:
                    errors.append(res)
            except Exception as e:
                errors.append({"status": "error", "csv_path": csv_p, "reason": str(e)})

    return {
        "status": "ok",
        "scanned_dirs": dirs_to_scan,
        "upgraded_count": len(upgraded),
        "skipped_count": len(skipped),
        "error_count": len(errors),
        "by_dir": by_dir,
        "upgraded": upgraded,
        "skipped": skipped,
        "errors": errors,
    }
