#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
SceneryX 2.0 | Deterministic FOQA Leg & Multi-Leg Rotation Duty Scoring Engine (Mini-Batch 12D)
===============================================================================================
Converts Lot 12C physical foqa_telemetry + gate punctuality into transparent, calibrated scores:
  - Pillar 1: Airmanship Score (0..100%, weight 70% of Leg Score)
  - Pillar 2: Cabin Comfort Score (0..100%, weight 30% of Leg Score, 100% passive)
  - Combined Leg Score (0..100%) + Grade (S >= 96, A 90-95, B 80-89, C 68-79, D < 68)
  - Multi-Leg Rotation Duty Summary:
      * Completed full rotation: avg_leg_score + commitment bonus (+0 / +3 / +6 / +9 pts, cap 100%)
      * Incomplete discarded rotation: avg_leg_score * (0.65 + 0.35 * ratio), grade capped at B
"""

from typing import Any, Dict, List, Optional


def _resolve_clearance_limits(aircraft_icao: str = "", aircraft_title: str = "") -> Dict[str, Any]:
    try:
        from foqa_capture import get_aircraft_clearance_limits
        return get_aircraft_clearance_limits(aircraft_icao, aircraft_title)
    except Exception:
        return {
            "profile_key": "DEFAULT",
            "tail_compressed_deg": 11.5,
            "tail_extended_deg": 13.2,
            "wingtip_bank_deg": 10.5,
        }


GRADE_ORDER = ("S", "A", "B", "C", "D")
COMPLETION_BONUS_BY_LEGS: Dict[int, float] = {
    1: 0.0,
    2: 3.0,
    3: 6.0,
    4: 9.0,
}


def score_to_grade(score: Optional[float], max_grade: Optional[str] = None) -> str:
    if score is None:
        return ""
    s = float(score)
    if s >= 96.0:
        g = "S"
    elif s >= 90.0:
        g = "A"
    elif s >= 80.0:
        g = "B"
    elif s >= 68.0:
        g = "C"
    else:
        g = "D"

    if max_grade and max_grade in GRADE_ORDER:
        if GRADE_ORDER.index(g) < GRADE_ORDER.index(max_grade):
            g = max_grade
    return g


def score_to_plus_grade(score: Optional[float]) -> tuple:
    """Returns (letter_grade, descriptor) for detailed Landing / Approach / FPS cards."""
    if score is None:
        return ("", "")
    s = float(score)
    if s >= 96.0:
        return ("A+", "Outstanding")
    if s >= 90.0:
        return ("A", "Excellent")
    if s >= 85.0:
        return ("B+", "Very Good")
    if s >= 80.0:
        return ("B", "Good")
    if s >= 74.0:
        return ("C+", "Fair")
    if s >= 68.0:
        return ("C", "Acceptable")
    if s >= 55.0:
        return ("D", "Rough")
    return ("F", "Critical")


def classify_landing_weather(ft: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Deterministic 4-tier Weather Difficulty Matrix for landing scoring (v2.0.3):
      Tier 0: CALM        (sev < 1.0)  -> strict precision tolerances, +0 bonus
      Tier 1: BREEZY      (1.0..2.4)   -> slightly widened positive-TD envelope, +2 bonus
      Tier 2: GUSTY & WET (2.5..4.4)   -> FCTM positive-landing & crab tolerances, +5 bonus
      Tier 3: SEVERE WX   (>= 4.5)     -> severe crosswind/gust/wet tolerances, +8 (+10 if >=30 kt XW)
    Hard structural safety limits (450+ fpm hard inspection, 650+ collapse, tail/wing strike,
    excursion, long landing) are NEVER relaxed.
    """
    d = ft if isinstance(ft, dict) else {}
    td_w = d.get("touchdown_wind") if isinstance(d.get("touchdown_wind"), dict) else {}
    xwind_kt = max(
        float(d.get("final_max_crosswind_kt") or 0.0),
        float(td_w.get("crosswind_kt") or 0.0),
    )
    gust_kt = float(d.get("final_gust_spread_kt") or 0.0)
    tailwind_kt = float(d.get("final_tailwind_kt") or 0.0)
    if td_w.get("headwind_kt") is not None and float(td_w["headwind_kt"]) < 0.0:
        tailwind_kt = max(tailwind_kt, abs(float(td_w["headwind_kt"])))
    min_vis_m = float(d["final_min_visibility_m"]) if d.get("final_min_visibility_m") is not None else None
    low_imc = bool(d.get("final_low_ceiling_imc", False)) or (min_vis_m is not None and min_vis_m < 1800.0)
    precip_active = bool(d.get("final_precip_active", False))

    sev = 0.0
    reasons: List[str] = []
    if xwind_kt >= 30.0:
        sev += 5.0
        reasons.append(f"{int(round(xwind_kt))} kt XW")
    elif xwind_kt >= 22.0:
        sev += 3.0
        reasons.append(f"{int(round(xwind_kt))} kt XW")
    elif xwind_kt >= 15.0:
        sev += 2.0
        reasons.append(f"{int(round(xwind_kt))} kt XW")
    elif xwind_kt >= 8.0:
        sev += 1.0
        reasons.append(f"{int(round(xwind_kt))} kt XW")

    if gust_kt >= 10.0:
        sev += 2.0
        reasons.append(f"+{int(round(gust_kt))} kt gusts")
    elif gust_kt >= 6.0:
        sev += 1.0
        reasons.append(f"+{int(round(gust_kt))} kt gusts")

    if precip_active:
        sev += 1.5
        reasons.append("Wet runway")
    if tailwind_kt >= 7.0:
        sev += 1.0
        reasons.append(f"{int(round(tailwind_kt))} kt TW")
    if low_imc:
        sev += 1.0
        reasons.append("Low vis / IMC")

    sev = round(sev, 1)
    if sev >= 5.0:
        tier = 3
        code = "SEVERE_WX"
        label = "SEVERE WX"
        bonus_pts = 10.0 if xwind_kt >= 30.0 else 8.0
        fpm_sweet = 340.0
        fpm_pos_max = 420.0
        air_sweet = 345.0
        cl_tol = 7.0
        align_tol = 6.0
        bank_tol = 4.4
        g_sweet = 1.48
        cabin_fpm = 330.0
        color = "#FB923C"
    elif sev >= 2.5:
        tier = 2
        code = "GUSTY_WET"
        label = "GUSTY & WET" if precip_active else "STRONG XW / GUSTY"
        bonus_pts = 5.0
        fpm_sweet = 290.0
        fpm_pos_max = 360.0
        air_sweet = 300.0
        cl_tol = 5.5
        align_tol = 4.5
        bank_tol = 3.6
        g_sweet = 1.40
        cabin_fpm = 290.0
        color = "#F59E0B"
    elif sev >= 1.0:
        tier = 1
        code = "BREEZY"
        label = "WET / BREEZY" if precip_active else "BREEZY"
        bonus_pts = 2.0
        fpm_sweet = 240.0
        fpm_pos_max = 310.0
        air_sweet = 260.0
        cl_tol = 4.2
        align_tol = 3.0
        bank_tol = 2.8
        g_sweet = 1.32
        cabin_fpm = 250.0
        color = "#38BDF8"
    else:
        tier = 0
        code = "CALM"
        label = "CALM"
        bonus_pts = 0.0
        fpm_sweet = 200.0
        fpm_pos_max = 260.0
        air_sweet = 240.0
        cl_tol = 3.5
        align_tol = 2.0
        bank_tol = 2.0
        g_sweet = 1.25
        cabin_fpm = 220.0
        color = "#94A3B8"

    return {
        "tier": tier,
        "code": code,
        "label": label,
        "severity": sev,
        "reasons": reasons,
        "summary": ", ".join(reasons) if reasons else "Calm dry conditions",
        "bonus_pts": bonus_pts,
        "fpm_sweet_max": fpm_sweet,
        "fpm_positive_max": fpm_pos_max,
        "airmanship_sweet_max": air_sweet,
        "cl_tol_m": cl_tol,
        "align_tol_deg": align_tol,
        "bank_tol_deg": bank_tol,
        "g_sweet_max": g_sweet,
        "cabin_fpm_start": cabin_fpm,
        "color": color,
        "adverse": tier >= 2,
    }


def evaluate_landing_report(
    foqa_telemetry: Optional[Dict[str, Any]],
    landing_fps: Optional[Dict[str, Any]] = None,
    structural_incidents: Optional[List[Dict[str, Any]]] = None,
    aircraft_icao: str = "",
    aircraft_title: str = "",
) -> Optional[Dict[str, Any]]:
    """
    Produces the complete high-precision Landing Report payload (v2.0.3):
      - 8 weather-adaptive Landing sub-scores (0..100) + Landing Score / Grade / Descriptor
      - Approach Score / Grade + gates at 1,000 ft & 500 ft + LOC/GS + threshold crossing
      - Frame Rate on Approach Score / Grade + [-150 s, +50 s] FPS stats & series
      - 2D Runway geometry, rollout polyline, flare, bounces, and weather mastery details
    """
    ft = foqa_telemetry if isinstance(foqa_telemetry, dict) else {}
    td_fpm = _safe_float_opt(ft.get("touchdown_fpm"))
    if td_fpm is None or td_fpm >= 0.0:
        return None
    abs_fpm = abs(td_fpm)
    td_g = _safe_float_opt(ft.get("touchdown_g"))
    td_pitch = _safe_float_opt(ft.get("touchdown_pitch_deg"))
    td_bank = _safe_float_opt(ft.get("touchdown_bank_deg"))
    td_ias = _safe_float_opt(ft.get("touchdown_ias_kt"))
    td_gs = _safe_float_opt(ft.get("touchdown_gs_kt"))
    td_align = _safe_float_opt(ft.get("touchdown_alignment_deg"))

    rwy_ok = bool(ft.get("runway_geometry_available", False))
    cl_m = _safe_float_opt(ft.get("centerline_offset_m", ft.get("centerline_m"))) if rwy_ok else None
    cl_signed = _safe_float_opt(ft.get("centerline_signed_m")) if rwy_ok else None
    cl_side = str(ft.get("centerline_side") or "").strip().upper() if rwy_ok else ""
    tdz_m = _safe_float_opt(ft.get("tdz_distance_m")) if rwy_ok else None
    tdz_pct = _safe_float_opt(ft.get("tdz_pct")) if rwy_ok else None
    tdz_cls = str(ft.get("tdz_class") or "").strip().upper() if rwy_ok else ""
    rwy_ident = ft.get("matched_runway_ident") if rwy_ok else None
    rwy_len_m = _safe_float_opt(ft.get("matched_runway_length_m")) if rwy_ok else None

    bounces = int(ft.get("bounce_count") or 0)
    bounce_max_ft = _safe_float_opt(ft.get("bounce_max_agl_ft"))

    eff_icao = str(aircraft_icao or ft.get("aircraft_icao") or "").strip().upper()
    eff_title = str(aircraft_title or ft.get("aircraft_title") or "").strip()
    limits = _resolve_clearance_limits(eff_icao, eff_title)
    lim_comp = float(limits["tail_compressed_deg"])
    lim_bank = float(limits["wingtip_bank_deg"])

    wx = classify_landing_weather(ft)
    incs = list(structural_incidents) if isinstance(structural_incidents, list) else detect_structural_incidents({
        **ft, "aircraft_icao": eff_icao, "aircraft_title": eff_title,
    })
    has_crit_struct = any(i.get("severity") == "critical" for i in incs)
    has_any_struct = len(incs) > 0
    unstab_forced = bool(ft.get("unstabilized_forced_landing", False))
    long_missed = bool(ft.get("long_landing_go_around_missed", False))

    # --- 1. Eight Weather-Adaptive Landing Sub-Scores (0..100) ---
    # 1a. Touchdown rate
    f_sweet = wx["fpm_sweet_max"]
    f_pos = wx["fpm_positive_max"]
    if abs_fpm <= f_sweet:
        s_td_rate = 100.0
        if abs_fpm < 45.0 and tdz_cls in ("DEEP_LANDING", "LONG_LANDING"):
            s_td_rate = 92.0  # Mild anti-float nudge when floating past optimal TDZ
    elif abs_fpm <= f_pos:
        s_td_rate = 100.0 - ((abs_fpm - f_sweet) / max(1.0, f_pos - f_sweet)) * 22.0
    elif abs_fpm <= 450.0:
        s_td_rate = 78.0 - ((abs_fpm - f_pos) / max(1.0, 450.0 - f_pos)) * 40.0
    elif abs_fpm <= 650.0:
        s_td_rate = 38.0 - ((abs_fpm - 450.0) / 200.0) * 38.0
    else:
        s_td_rate = 0.0
    s_td_rate = round(max(0.0, min(100.0, s_td_rate)))

    # 1b. Centreline (stricter 2.5 m precision bullseye in CALM, widening cleanly up to 7.0 m in SEVERE WX)
    s_cl = None
    if cl_m is not None:
        cl_t = 2.5 if wx["tier"] == 0 else wx["cl_tol_m"]
        if cl_m <= cl_t:
            s_cl = 100.0
        elif cl_m <= 15.0:
            s_cl = 100.0 - ((cl_m - cl_t) / max(1.0, 15.0 - cl_t)) * 86.0
        else:
            s_cl = max(0.0, 14.0 - (cl_m - 15.0) * 2.5)
        s_cl = round(max(0.0, min(100.0, s_cl)))

    # 1c. G-force
    s_g = None
    if td_g is not None:
        g_sw = wx["g_sweet_max"]
        if td_g <= g_sw:
            s_g = 100.0
        elif td_g <= 1.85:
            s_g = 100.0 - ((td_g - g_sw) / max(0.05, 1.85 - g_sw)) * 45.0
        elif td_g <= 2.60:
            s_g = 55.0 - ((td_g - 1.85) / 0.75) * 55.0
        else:
            s_g = 0.0
        s_g = round(max(0.0, min(100.0, s_g)))

    # 1d. Pitch
    s_pitch = None
    if td_pitch is not None:
        safe_hi = max(5.0, lim_comp - 2.2)
        if 0.5 <= td_pitch <= safe_hi:
            s_pitch = 100.0
        elif td_pitch < 0.5:
            s_pitch = max(15.0, 100.0 - (0.5 - td_pitch) * 18.0)
        elif td_pitch < lim_comp:
            s_pitch = 100.0 - ((td_pitch - safe_hi) / max(0.5, lim_comp - safe_hi)) * 60.0
        else:
            s_pitch = 0.0
        s_pitch = round(max(0.0, min(100.0, s_pitch)))

    # 1e. Touchdown zone (classify_tdz returns OPTIMAL_TDZ / DEEP_LANDING / SHORT_LANDING / LONG_LANDING)
    s_tdz = None
    if rwy_ok and tdz_cls:
        if tdz_cls in ("OPTIMAL_TDZ", "TDZ_OPTIMAL"):
            s_tdz = 100
        elif tdz_cls == "DEEP_LANDING":
            s_tdz = 74
        elif tdz_cls == "SHORT_LANDING":
            s_tdz = 40
        else:
            s_tdz = 15

    # 1f. Alignment
    s_align = None
    if td_align is not None:
        a_abs = abs(td_align)
        a_tol = wx["align_tol_deg"]
        if a_abs <= a_tol:
            s_align = 100.0
        elif a_abs <= 15.0:
            s_align = 100.0 - ((a_abs - a_tol) / max(1.0, 15.0 - a_tol)) * 75.0
        else:
            s_align = max(0.0, 25.0 - (a_abs - 15.0) * 2.5)
        s_align = round(max(0.0, min(100.0, s_align)))

    # 1g. Bank
    s_bank = None
    if td_bank is not None:
        b_abs = abs(td_bank)
        b_tol = wx["bank_tol_deg"]
        if b_abs <= b_tol:
            s_bank = 100.0
        elif b_abs < lim_bank:
            s_bank = 100.0 - ((b_abs - b_tol) / max(0.5, lim_bank - b_tol)) * 85.0
        else:
            s_bank = 0.0
        s_bank = round(max(0.0, min(100.0, s_bank)))

    # 1h. Bounces
    if bounces <= 0:
        s_bounces = 100
    elif bounces == 1:
        s_bounces = 65 if (bounce_max_ft is None or bounce_max_ft <= 3.0) else 45
    elif bounces == 2:
        s_bounces = 25
    else:
        s_bounces = 0

    weighted_items = [
        (s_td_rate, 0.24),
        (s_cl, 0.16),
        (s_g, 0.12),
        (s_pitch, 0.10),
        (s_tdz, 0.14),
        (s_align, 0.08),
        (s_bank, 0.08),
        (s_bounces, 0.08),
    ]
    w_sum = sum(w for val, w in weighted_items if val is not None)
    raw_land = sum(val * w for val, w in weighted_items if val is not None) / max(0.01, w_sum)

    # Weather Mastery Bonus: ONLY awarded when touchdown is genuinely safe & structurally clean
    safe_wx = bool(
        not has_any_struct
        and not unstab_forced
        and tdz_cls != "LONG_LANDING"
        and not long_missed
        and abs_fpm < 420.0
        and (td_g is None or td_g < 2.0)
        and bounces <= 1
    )
    wx_bonus_awarded = round(float(wx["bonus_pts"]), 1) if (safe_wx and wx["bonus_pts"] > 0.0) else 0.0
    land_score = min(100.0, raw_land + wx_bonus_awarded)
    if has_crit_struct:
        land_score = min(land_score, 52.0)
    elif has_any_struct:
        land_score = min(land_score, 68.0)
    land_score = round(max(0.0, min(100.0, land_score)))
    land_grade, land_label = score_to_plus_grade(land_score)

    # Touchdown quality tag (weather-aware: Positive vs Smooth vs Firm vs Hard)
    if abs_fpm >= 450.0 or (td_g is not None and td_g >= 2.0):
        td_quality = "Hard"
    elif abs_fpm > f_pos:
        td_quality = "Firm"
    elif abs_fpm > f_sweet:
        td_quality = "Firm" if wx["tier"] == 0 else "Positive"
    elif wx["tier"] >= 1 and abs_fpm >= 150.0:
        td_quality = "Positive"
    elif abs_fpm < 120.0:
        td_quality = "Smooth"
    else:
        td_quality = "Firm" if (wx["tier"] == 0 and abs_fpm >= 220.0) else "Smooth"

    # --- 2. Approach Score (0..100) ---
    app_det = ft.get("approach_detail") if isinstance(ft.get("approach_detail"), dict) else {}
    app_entered = bool(ft.get("approach_gate_entered", False))
    stab_1000 = ft.get("stabilized_1000ft")
    gp_dev_flag = bool(ft.get("glidepath_deviation", False))
    max_loc = app_det.get("max_loc_dev") if isinstance(app_det.get("max_loc_dev"), dict) else None
    max_gs = app_det.get("max_gs_dev") if isinstance(app_det.get("max_gs_dev"), dict) else None
    hi_sink = _safe_float_opt(app_det.get("highest_descent_fpm"))

    app_score_val = 100.0
    if unstab_forced:
        app_score_val -= 38.0
    elif stab_1000 is False:
        app_score_val -= 24.0
    elif gp_dev_flag:
        app_score_val -= 8.0
    if max_loc and _safe_float_opt(max_loc.get("dots")) is not None:
        ld = float(max_loc["dots"])
        if ld > 0.8:
            app_score_val -= min(14.0, (ld - 0.8) * 10.0)
    if max_gs and _safe_float_opt(max_gs.get("dots")) is not None:
        gd = float(max_gs["dots"])
        if gd > 0.8:
            app_score_val -= min(14.0, (gd - 0.8) * 10.0)
    if hi_sink is not None and hi_sink > 1150.0:
        app_score_val -= min(12.0, (hi_sink - 1150.0) / 35.0)
    app_score = round(max(0.0, min(100.0, app_score_val)))
    app_grade, app_label = score_to_plus_grade(app_score)
    if stab_1000 is False or unstab_forced:
        app_status = "Unstabilized passing 1,000 ft"
    elif gp_dev_flag:
        app_status = "Minor glidepath drift below 1,000 ft"
    elif app_entered:
        app_status = "Stable from 1,000 ft"
    else:
        app_status = "Visual / short pattern"

    # --- 3. Approach FPS Score (0..100) ---
    lfps = landing_fps if isinstance(landing_fps, dict) else (ft.get("landing_fps") if isinstance(ft.get("landing_fps"), dict) else None)
    fps_card = None
    if lfps and lfps.get("approach_avg_fps") is not None:
        avg_f = float(lfps["approach_avg_fps"])
        min_f = float(lfps.get("approach_min_fps") or avg_f)
        dips_s = float(lfps.get("dips_under_20_sec") or 0.0)
        f_score = 100.0
        if dips_s > 0.0:
            f_score -= min(55.0, dips_s * 3.5)
        if avg_f < 24.0:
            f_score -= min(30.0, (24.0 - avg_f) * 3.0)
        if min_f < 18.0:
            f_score -= min(15.0, (18.0 - min_f) * 2.0)
        f_score_i = round(max(0.0, min(100.0, f_score)))
        fg, fl = score_to_plus_grade(f_score_i)
        fps_card = {
            **lfps,
            "score": f_score_i,
            "grade": fg,
            "label": fl,
        }

    return {
        "version": 1,
        "runway_ident": rwy_ident,
        "runway_length_m": round(rwy_len_m, 0) if rwy_len_m is not None else None,
        "touchdown_zulu_str": ft.get("touchdown_zulu_str"),
        "touchdown_weight_t": ft.get("touchdown_weight_t"),
        "touchdown_oat_c": ft.get("touchdown_oat_c"),
        "touchdown_wind": ft.get("touchdown_wind"),
        "weather": {
            "tier": wx["tier"],
            "code": wx["code"],
            "label": wx["label"],
            "severity": wx["severity"],
            "summary": wx["summary"],
            "color": wx["color"],
            "bonus_potential": wx["bonus_pts"],
            "bonus_awarded": wx_bonus_awarded,
        },
        "landing_score": land_score,
        "landing_grade": land_grade,
        "landing_label": land_label,
        "td_quality": td_quality,
        "touchdown": {
            "fpm": round(abs_fpm),
            "fpm_signed": round(td_fpm, 1),
            "g_force": round(td_g, 2) if td_g is not None else None,
            "tdz_distance_m": round(tdz_m, 0) if tdz_m is not None else None,
            "tdz_pct": round(tdz_pct, 1) if tdz_pct is not None else None,
            "tdz_class": tdz_cls or None,
            "centerline_offset_m": round(cl_m, 1) if cl_m is not None else None,
            "centerline_signed_m": round(cl_signed, 2) if cl_signed is not None else None,
            "centerline_side": cl_side or None,
            "pitch_deg": round(td_pitch, 1) if td_pitch is not None else None,
            "bank_deg": round(td_bank, 1) if td_bank is not None else None,
            "ias_kt": round(td_ias, 0) if td_ias is not None else None,
            "gs_kt": round(td_gs, 0) if td_gs is not None else None,
            "alignment_deg": round(td_align, 1) if td_align is not None else None,
            "flaps_pct": ft.get("touchdown_flaps_pct"),
            "flaps_label": ft.get("touchdown_flaps_label"),
            "bounce_count": bounces,
            "bounce_max_agl_ft": bounce_max_ft,
            "flare_duration_s": ft.get("flare_duration_s"),
            "flare_distance_m": ft.get("flare_distance_m"),
        },
        "subscores": {
            "touchdown_rate": s_td_rate,
            "centreline": s_cl,
            "g_force": s_g,
            "pitch": s_pitch,
            "touchdown_zone": s_tdz,
            "alignment": s_align,
            "bank": s_bank,
            "bounces": s_bounces,
        },
        "rollout": {
            "spoilers_deploy_delay_s": ft.get("spoilers_deploy_delay_s"),
            "to_30kt_s": ft.get("rollout_to_30kt_s"),
            "to_30kt_dist_m": ft.get("rollout_to_30kt_dist_m"),
            "avg_decel_g": ft.get("rollout_avg_decel_g"),
            "runway_remaining_at_30kt_m": ft.get("runway_remaining_at_30kt_m"),
            "path": list(ft.get("rollout_path") or []),
        },
        "profile": list(ft.get("landing_profile") or []),
        "approach": {
            "score": app_score,
            "grade": app_grade,
            "label": app_label,
            "status": app_status,
            "stabilized_1000ft": stab_1000,
            "unstabilized_reasons": list(ft.get("unstabilized_reasons") or []),
            "ap_off_agl_ft": app_det.get("ap_off_agl_ft"),
            "athr_off_agl_ft": app_det.get("athr_off_agl_ft"),
            "approach_median_ias_kt": app_det.get("approach_median_ias_kt"),
            "threshold_crossing_ft": app_det.get("threshold_crossing_ft"),
            "threshold_crossing_ias_kt": app_det.get("threshold_crossing_ias_kt"),
            "highest_descent_fpm": app_det.get("highest_descent_fpm"),
            "highest_descent_alt_ft": app_det.get("highest_descent_alt_ft"),
            "gate_1000ft": app_det.get("gate_1000ft"),
            "gate_500ft": app_det.get("gate_500ft"),
            "max_loc_dev": max_loc,
            "max_gs_dev": max_gs,
        },
        "fps": fps_card,
    }


def extract_ofp_min_reserve_kg(ofp_dict: Optional[Dict[str, Any]]) -> Optional[float]:
    """Extracts legal minimum reserve (finres + altn) in kg from a SimBrief OFP snapshot if available."""
    if not isinstance(ofp_dict, dict):
        return None
    fuel_obj = ofp_dict.get("fuel") if isinstance(ofp_dict.get("fuel"), dict) else ofp_dict
    units = str(
        (ofp_dict.get("params") or {}).get("units")
        if isinstance(ofp_dict.get("params"), dict)
        else (ofp_dict.get("units") or "kgs")
    ).strip().lower()
    factor = 0.45359237 if "lb" in units else 1.0

    finres = None
    altn = None
    for k in ("reserve", "finres", "fuel_reserve", "finres_kg"):
        if fuel_obj.get(k) is not None:
            try:
                v = float(fuel_obj[k])
                if v > 0:
                    finres = v * (1.0 if k.endswith("_kg") else factor)
                    break
            except Exception:
                pass
    for k in ("alternate_burn", "altn", "fuel_altn", "altn_kg"):
        if fuel_obj.get(k) is not None:
            try:
                v = float(fuel_obj[k])
                if v >= 0:
                    altn = v * (1.0 if k.endswith("_kg") else factor)
                    break
            except Exception:
                pass
    if finres is not None:
        return round(finres + (altn or 0.0), 1)
    return None


def evaluate_leg_foqa(
    foqa_telemetry: Optional[Dict[str, Any]],
    arr_delta_min: Optional[int] = 0,
    leg_index: int = 0,
    prev_leg_inherited_delay_min: float = 0.0,
    diverted: bool = False,
    ofp_min_reserve_kg: Optional[float] = None,
    is_widebody: Optional[bool] = None,
    aircraft_icao: Optional[str] = None,
    aircraft_title: Optional[str] = None,
    arr_icao: Optional[str] = None,
    planned_arr_icao: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Computes deterministic Airmanship (70%), Cabin Comfort (30%), Weather Bonus,
    Combined Leg Score (0..100%), Grade (S/A/B/C/D), flags, and structured details.
    """
    ft = dict(foqa_telemetry) if isinstance(foqa_telemetry, dict) else {}
    eff_ac_icao = str(aircraft_icao or ft.get("aircraft_icao") or "").strip().upper()
    eff_ac_title = str(aircraft_title or ft.get("aircraft_title") or "").strip()
    eff_arr_icao = str(arr_icao or ft.get("arr_icao") or "").strip().upper()
    eff_planned_arr = str(planned_arr_icao or ft.get("planned_arr_icao") or eff_arr_icao).strip().upper()
    widebody = bool(is_widebody) if is_widebody is not None else bool(ft.get("is_widebody", False))

    # Extract live physical sensors
    td_fpm = ft.get("touchdown_fpm")
    td_fpm_f = float(td_fpm) if td_fpm is not None else None
    has_td_telemetry = bool(td_fpm_f is not None and td_fpm_f < 0.0)
    abs_fpm = abs(td_fpm_f) if has_td_telemetry else None
    td_g = float(ft["touchdown_g"]) if ft.get("touchdown_g") is not None else None

    rwy_geom_ok = bool(ft.get("runway_geometry_available", False))
    cl_m = float(ft["centerline_offset_m"]) if (rwy_geom_ok and ft.get("centerline_offset_m") is not None) else None
    tdz_pct = float(ft["tdz_pct"]) if (rwy_geom_ok and ft.get("tdz_pct") is not None) else None
    tdz_class = str(ft.get("tdz_class") or "").strip().upper() if rwy_geom_ok else ""
    long_ga_missed = bool(ft.get("long_landing_go_around_missed", False)) if rwy_geom_ok else False

    unstab_forced = bool(ft.get("unstabilized_forced_landing", False))
    balked_landings = [dict(b) for b in (ft.get("balked_landings") or []) if isinstance(b, dict)]
    airborne_go_arounds = int(
        ft.get("airborne_go_arounds")
        if ft.get("airborne_go_arounds") is not None
        else (ft.get("go_around_count") or 0)
    )
    # Strict separation: NEVER award GOOD DECISION: GO-AROUND on a Balked Landing without a pure airborne go-around!
    good_ga = bool(ft.get("good_decision_go_around", False) and (airborne_go_arounds > 0 or len(balked_landings) == 0))
    if airborne_go_arounds <= 0 and len(balked_landings) > 0:
        good_ga = False
    good_ga_unstable_or_wx = bool(ft.get("good_ga_unstable_or_wx", False))
    go_arounds = airborne_go_arounds
    stab_1000 = ft.get("stabilized_1000ft")

    xwind_kt = float(ft.get("final_max_crosswind_kt") or 0.0)
    gust_kt = float(ft.get("final_gust_spread_kt") or 0.0)
    tailwind_kt = float(ft.get("final_tailwind_kt") or 0.0)
    min_vis_m = float(ft["final_min_visibility_m"]) if ft.get("final_min_visibility_m") is not None else None
    low_imc = bool(ft.get("final_low_ceiling_imc", False))
    precip_active = bool(ft.get("final_precip_active", False))

    wx_profile = classify_landing_weather(ft)
    adverse_wx = bool(wx_profile["adverse"])

    # =========================================================================
    # PILLAR 1: AIRMANSHIP SCORE (0..100%, Weight 70%)
    # =========================================================================
    air_score = 100.0
    deductions: List[Dict[str, Any]] = []
    bonuses: List[Dict[str, Any]] = []
    flags: List[str] = []

    def _deduct(code: str, pts: float, label: str, detail: str = ""):
        nonlocal air_score
        p = round(max(0.0, float(pts)), 1)
        if p <= 0.0:
            return
        air_score -= p
        deductions.append({"code": code, "points": -p, "label": label, "detail": detail})
        if label and label not in flags:
            flags.append(label)

    # 1A. Touchdown Vertical Speed & Peak G (4-Tier Weather-Adaptive Positive-Touchdown Aware)
    # A landing may ONLY be labeled Firm when actual vertical speed is genuinely firm
    # relative to live weather difficulty (240 CALM / 260 BREEZY / 300 GUSTY&WET / 345 SEVERE).
    # Hard structural limits (450+ inspection, 550+ hard, 650+ collapse) are NEVER relaxed.
    sweet_max_fpm = float(wx_profile["airmanship_sweet_max"])
    firm_upper_fpm = max(360.0, float(wx_profile["fpm_positive_max"]))

    if abs_fpm is not None:
        if abs_fpm > 550.0 or (td_g is not None and td_g > 1.85 and abs_fpm >= 220.0):
            _deduct("HARD_LANDING", 35.0, "HARD LANDING", f"-{int(round(abs_fpm))} fpm" + (f" / {td_g:.2f}G" if td_g else ""))
        elif abs_fpm > firm_upper_fpm:
            pts = 10.0 + ((abs_fpm - firm_upper_fpm) / max(1.0, 550.0 - firm_upper_fpm)) * 18.0
            _deduct("FIRM_HARD_TD", pts, "HARD LANDING", f"-{int(round(abs_fpm))} fpm")
        elif td_g is not None and td_g > 1.75 and abs_fpm >= 220.0:
            g_pts = 6.0 + ((td_g - 1.75) / max(0.05, 1.85 - 1.75)) * 10.0
            _deduct("FIRM_G_LOAD", min(18.0, g_pts), "HARD LANDING", f"-{int(round(abs_fpm))} fpm / {td_g:.2f}G")
        elif abs_fpm >= sweet_max_fpm:
            span = max(1.0, firm_upper_fpm - sweet_max_fpm)
            pts = ((abs_fpm - sweet_max_fpm) / span) * (7.0 if wx_profile["tier"] >= 2 else 10.0)
            _deduct("FIRM_TD", pts, "FIRM LANDING", f"-{int(round(abs_fpm))} fpm")
        elif abs_fpm < 50.0 and tdz_class == "DEEP_LANDING":
            _deduct("SOFT_FLOAT", 3.0, "SOFT FLOAT", f"-{int(round(abs_fpm))} fpm deep")

    # 1B. Centerline Tracking (skipped cleanly when runway_geometry_available == False)
    if cl_m is not None:
        cl_tol = float(wx_profile["cl_tol_m"])
        if cl_m > 12.0:
            _deduct("OFF_CENTERLINE", 18.0, "OFF CENTERLINE", f"{cl_m:.1f}m offset")
        elif cl_m > cl_tol:
            cl_pts = ((cl_m - cl_tol) / max(1.0, 12.0 - cl_tol)) * 12.0
            _deduct("CENTERLINE_DRIFT", cl_pts, "CENTERLINE DRIFT", f"{cl_m:.1f}m offset")

    # 1C. Touchdown Zone Discipline (skipped cleanly when runway_geometry_available == False)
    if rwy_geom_ok and tdz_class:
        if tdz_class == "LONG_LANDING" or long_ga_missed:
            _deduct("LONG_LANDING", 28.0, "LONG LANDING - GA MISSED", f"{tdz_pct:.0f}% runway" if tdz_pct is not None else "")
        elif tdz_class == "SHORT_LANDING":
            _deduct("SHORT_LANDING", 20.0, "SHORT LANDING", f"{tdz_pct:.1f}% runway" if tdz_pct is not None else "")
        elif tdz_class == "DEEP_LANDING":
            _deduct("DEEP_LANDING", 5.0, "DEEP LANDING", f"{tdz_pct:.0f}% runway" if tdz_pct is not None else "")

    # 1D. 1000 ft RA Stabilized Approach Gate, Airborne Go-Around & Balked Landing (Touch & Go)
    glidepath_dev_only = bool(ft.get("glidepath_deviation", False) and not unstab_forced and not good_ga)
    if unstab_forced:
        reasons = ft.get("unstabilized_reasons") or []
        _deduct("UNSTABILIZED_FORCED", 30.0, "UNSTABILIZED FORCED LANDING", ", ".join(str(r) for r in reasons))
    elif glidepath_dev_only:
        _deduct("GLIDEPATH_DEV", 6.0, "GLIDEPATH DEVIATION", "Minor glidepath drift on final")
    elif good_ga:
        bonuses.append({"code": "GOOD_DECISION_GA", "points": 3.0, "label": "GOOD DECISION: GO-AROUND"})
        air_score += 3.0

    # Dedicated proportional Balked Landing / Touch & Go penalty (separate from final touchdown!)
    balked_landing_pts_delta = 0
    balked_landing_hard = False
    if balked_landings:
        worst_balked_fpm = max(
            (abs(float(b["fpm"])) for b in balked_landings if b.get("fpm") is not None),
            default=0.0,
        )
        balked_landing_hard = bool(
            worst_balked_fpm > 450.0 or any(bool(b.get("hard")) for b in balked_landings)
        )
        if balked_landing_hard:
            balked_landing_pts_delta = -25
            _deduct(
                "BALKED_LANDING_HARD",
                18.0,
                "BALKED LANDING / TOUCH & GO",
                f"Attempt #1 -{int(round(worst_balked_fpm))} fpm (mechanical stress)",
            )
        else:
            balked_landing_pts_delta = -10
            det_txt = f"Attempt #1 -{int(round(worst_balked_fpm))} fpm" if worst_balked_fpm > 0.0 else "Rejected runway contact"
            _deduct("BALKED_LANDING", 8.0, "BALKED LANDING / TOUCH & GO", det_txt)

    good_ga_pts_bonus = 15 if (good_ga and airborne_go_arounds > 0 and (good_ga_unstable_or_wx or adverse_wx)) else 0

    # 1E. Aircraft Speed & Configuration Envelope
    if ft.get("speed_250_below_10k_violated"):
        _deduct("SPEED_250_BELOW_10K", 10.0, ">250KT BELOW FL100", f"max {ft.get('max_ias_below_10k_kt', 0)} kt")
    if ft.get("vmo_overspeed_violated"):
        _deduct("VMO_OVERSPEED", 15.0, "OVERSPEED", f"max {ft.get('max_overspeed_kt', 0)} kt")
    if ft.get("flap_overspeed_violated"):
        _deduct("FLAP_OVERSPEED", 12.0, "FLAPS OVERSPEED")
    if ft.get("gear_overspeed_violated"):
        _deduct("GEAR_OVERSPEED", 12.0, "GEAR OVERSPEED")
    if ft.get("gear_forgotten_climb"):
        _deduct("GEAR_FORGOTTEN_CLIMB", 8.0, "LATE GEAR RETRACT")

    # 1F. Fuel Reserve Discipline at Gate IN
    fuel_kg = ft.get("gate_in_fuel_kg")
    min_res_kg = float(ofp_min_reserve_kg) if (ofp_min_reserve_kg is not None and float(ofp_min_reserve_kg) > 0) else (2500.0 if widebody else 900.0)
    fuel_reserve_ok: Optional[bool] = None
    if fuel_kg is not None:
        try:
            f_val = float(fuel_kg)
            if f_val > 0.0:
                if f_val < min_res_kg:
                    fuel_reserve_ok = False
                    _deduct("LOW_FUEL_RESERVE", 15.0, "LOW FUEL RESERVE", f"{int(round(f_val))} kg < {int(round(min_res_kg))} kg")
                else:
                    fuel_reserve_ok = True
        except Exception:
            pass

    # 1F2. Calibrated Structural Incidents (v2.0.1: genuine airframe-specific Tail Strike / Wingtip Scrape)
    _struct_probe = {
        **ft,
        "aircraft_icao": eff_ac_icao,
        "aircraft_title": eff_ac_title,
        "touchdown_fpm": round(td_fpm_f, 1) if td_fpm_f is not None else None,
        "touchdown_g": round(td_g, 2) if td_g is not None else None,
        "centerline_m": round(cl_m, 2) if cl_m is not None else None,
        "tdz_pct": round(tdz_pct, 1) if tdz_pct is not None else None,
    }
    _struct_incidents = detect_structural_incidents(_struct_probe)
    _struct_by_code = {i["code"]: i for i in _struct_incidents}
    has_structural_cap = False
    if "TAIL_STRIKE" in _struct_by_code:
        _ts_i = _struct_by_code["TAIL_STRIKE"]
        _deduct("TAIL_STRIKE", 30.0, "TAIL STRIKE", str(_ts_i.get("detail") or ""))
        has_structural_cap = True
    if "WINGTIP_POD_SCRAPE" in _struct_by_code:
        _ws_i = _struct_by_code["WINGTIP_POD_SCRAPE"]
        _deduct("WINGTIP_POD_SCRAPE", 30.0, "WINGTIP / POD SCRAPE", str(_ws_i.get("detail") or ""))
        has_structural_cap = True
    has_any_crit_structural = any(i.get("severity") == "critical" for i in _struct_incidents)

    # 1G. 4-Tier Weather Mastery Bonus (+2..+10 pts, ONLY from live final sensors & safe landing with zero structural alerts)
    has_any_struct_inc = len(_struct_incidents) > 0
    safe_for_wx_bonus = bool(
        has_td_telemetry
        and not unstab_forced
        and not has_any_crit_structural
        and not has_any_struct_inc
        and tdz_class != "LONG_LANDING"
        and not long_ga_missed
        and (td_fpm_f is not None and td_fpm_f > -420.0)
    )
    wx_bonus = 0.0
    if safe_for_wx_bonus and float(wx_profile["bonus_pts"]) > 0.0:
        wx_bonus = round(float(wx_profile["bonus_pts"]), 1)
        bonuses.append({
            "code": "ADVERSE_WX_BONUS",
            "points": wx_bonus,
            "label": f"{wx_profile['label']} +{int(round(wx_bonus))}",
            "detail": wx_profile["summary"],
        })
        air_score += wx_bonus

    # Mini-Batch 17B Zero-Telemetry Guard: NEVER default Airmanship to 100% when touchdown telemetry is missing!
    airmanship_score = round(max(0.0, min(100.0, air_score)), 1) if has_td_telemetry else None

    # =========================================================================
    # PILLAR 2: CABIN COMFORT SCORE (0..100%, Weight 30%, 100% Passive)
    # =========================================================================
    # 2A. Gate Punctuality (OTP - 40% of Cabin Comfort) with Anti-Double-Jeopardy on Leg 2+
    eff_delta = None
    if diverted:
        otp_score = 45.0
    elif arr_delta_min is None:
        otp_score = 100.0
    else:
        raw_d = float(arr_delta_min)
        if int(leg_index) >= 1 and float(prev_leg_inherited_delay_min or 0.0) > 0.0:
            eff_delta = min(raw_d, raw_d - max(0.0, float(prev_leg_inherited_delay_min) * 0.7))
        else:
            eff_delta = raw_d

        if -15.0 <= eff_delta <= 15.0:
            otp_score = 100.0
        elif eff_delta > 15.0:
            otp_score = max(25.0, 100.0 - (eff_delta - 15.0) * 1.8)
        else:
            # Early arrival (< -15 min) is never penalized: stays within 95..100 pts ("EARLY")
            otp_score = max(95.0, 100.0 - min(5.0, (abs(eff_delta) - 15.0) * 0.15))

    # 2B. In-Flight Attitude Smoothness (30% of Cabin Comfort - Zero Seatbelts, Zero Weather Vertical G)
    att_score = 100.0
    max_bank = float(ft.get("max_abs_bank_deg") or 0.0)
    max_pitch_up = float(ft.get("max_pitch_up_deg") or 0.0)
    min_pitch_down = float(ft.get("min_pitch_down_deg") or 0.0)
    if max_bank > 32.0:
        att_score -= min(25.0, (max_bank - 32.0) * 3.0)
    if max_pitch_up > 20.0:
        att_score -= min(20.0, (max_pitch_up - 20.0) * 3.0)
    if min_pitch_down < -8.0:
        att_score -= min(20.0, (abs(min_pitch_down) - 8.0) * 3.0)
    att_score = max(0.0, min(100.0, att_score))

    # 2C. Touchdown & Rollout Braking Comfort (30% of Cabin Comfort, Weather-Tier Aware)
    td_brk_score = 100.0
    cabin_fpm_start = float(wx_profile["cabin_fpm_start"])
    if abs_fpm is not None and abs_fpm > cabin_fpm_start:
        td_brk_score -= min(45.0, ((abs_fpm - cabin_fpm_start) / max(100.0, 550.0 - cabin_fpm_start)) * 45.0)
    max_brk_g = float(ft.get("max_braking_decel_g") or 0.0)
    if max_brk_g > 0.36:
        td_brk_score -= 10.0 + min(30.0, ((max_brk_g - 0.36) / 0.20) * 30.0)
    elif max_brk_g > 0.28:
        td_brk_score -= ((max_brk_g - 0.28) / 0.08) * 10.0
    td_brk_score = max(0.0, min(100.0, td_brk_score))

    cabin_comfort_score = round(
        max(0.0, min(100.0, 0.40 * otp_score + 0.30 * att_score + 0.30 * td_brk_score)),
        1,
    )

    is_firm_touchdown = bool(abs_fpm is not None and abs_fpm >= sweet_max_fpm)
    if att_score < 80.0:
        cabin_descriptor = "Rough Maneuvering"
    elif otp_score < 78.0:
        cabin_descriptor = "Delayed Arrival"
    elif td_brk_score < 80.0:
        if is_firm_touchdown:
            cabin_descriptor = "Firm Arrival"
        elif max_brk_g > 0.28:
            cabin_descriptor = "Brisk Rollout Braking"
        else:
            cabin_descriptor = "Smooth Touchdown"
    elif cabin_comfort_score >= 95.0 and otp_score >= 95.0:
        cabin_descriptor = "Crisp & Punctual"
    elif abs_fpm is not None and abs_fpm < 160.0:
        cabin_descriptor = "Smooth Touchdown"
    else:
        cabin_descriptor = "Smooth Ride"

    # =========================================================================
    # COMBINED LEG SCORE & GRADE (Mini-Batch 17B Zero-Telemetry Guard)
    # =========================================================================
    if not has_td_telemetry:
        leg_score = None
        leg_grade = ""
        cabin_descriptor = "Diverted" if diverted else "Telemetry Unavailable"
    else:
        leg_score = round(max(0.0, min(100.0, 0.70 * airmanship_score + 0.30 * cabin_comfort_score)), 1)
        leg_grade = score_to_grade(leg_score, max_grade="C" if has_structural_cap else None)

    weather_tags = [str(t).strip().upper() for t in (ft.get("weather_tags") or []) if str(t).strip()]
    notable_tags: List[str] = []
    if good_ga and airborne_go_arounds > 0:
        notable_tags.append("GOOD DECISION: GO-AROUND")
    if balked_landings:
        notable_tags.append("BALKED LANDING / TOUCH & GO")
    for wt in weather_tags[:2]:
        notable_tags.append(wt)
    for fl in flags[:2]:
        if fl not in notable_tags:
            notable_tags.append(fl)

    # Mini-Batch 15V + v2.0.1 + 17B: Evaluate calibrated structural incidents & deterministic English FOQA debrief
    debrief_input = {
        **ft,
        "arr_icao": eff_arr_icao,
        "planned_arr_icao": eff_planned_arr,
        "diverted": bool(diverted),
        "telemetry_incomplete": bool(not has_td_telemetry),
        "aircraft_icao": eff_ac_icao,
        "aircraft_title": eff_ac_title,
        "leg_score": leg_score,
        "leg_grade": leg_grade,
        "airmanship_score": airmanship_score,
        "cabin_comfort_score": cabin_comfort_score,
        "touchdown_fpm": round(td_fpm_f, 1) if has_td_telemetry else None,
        "touchdown_g": round(td_g, 2) if td_g is not None else None,
        "centerline_m": round(cl_m, 2) if cl_m is not None else None,
        "tdz_pct": round(tdz_pct, 1) if tdz_pct is not None else None,
        "stabilized_1000ft": stab_1000,
        "airborne_go_arounds": airborne_go_arounds,
        "go_arounds": airborne_go_arounds,
        "balked_landings": balked_landings,
        "max_crosswind_kt": round(xwind_kt, 1),
        "arr_delay_min": int(arr_delta_min) if arr_delta_min is not None else None,
    }
    debrief_bundle = generate_foqa_debrief(debrief_input)
    _ts_inc = next((i for i in debrief_bundle["incidents"] if i.get("code") == "TAIL_STRIKE"), None)
    _ws_inc = next((i for i in debrief_bundle["incidents"] if i.get("code") == "WINGTIP_POD_SCRAPE"), None)
    landing_report = evaluate_landing_report(
        ft,
        landing_fps=ft.get("landing_fps"),
        structural_incidents=debrief_bundle["incidents"],
        aircraft_icao=eff_ac_icao,
        aircraft_title=eff_ac_title,
    ) if has_td_telemetry else None

    return {
        "leg_score": leg_score,
        "leg_grade": leg_grade,
        "airmanship_score": airmanship_score,
        "cabin_comfort_score": cabin_comfort_score,
        "cabin_descriptor": cabin_descriptor,
        "telemetry_incomplete": bool(not has_td_telemetry),
        "diverted": bool(diverted),
        "weather_bonus": wx_bonus,
        "weather_tier": {
            "tier": wx_profile["tier"],
            "code": wx_profile["code"],
            "label": wx_profile["label"],
            "severity": wx_profile["severity"],
            "summary": wx_profile["summary"],
            "color": wx_profile["color"],
            "bonus_awarded": wx_bonus,
        },
        "landing_report": landing_report,
        "weather_tags": weather_tags,
        "adverse_weather_applied": adverse_wx,
        "notable_tags": notable_tags,
        "flags": flags,
        "deductions": deductions,
        "bonuses": bonuses,
        "aircraft_icao": eff_ac_icao,
        "aircraft_title": eff_ac_title,
        "touchdown_fpm": round(td_fpm_f, 1) if td_fpm_f is not None else None,
        "touchdown_g": round(td_g, 2) if td_g is not None else None,
        "touchdown_pitch_deg": ft.get("touchdown_pitch_deg"),
        "touchdown_bank_deg": ft.get("touchdown_bank_deg"),
        "takeoff_max_pitch_low_agl_deg": ft.get("takeoff_max_pitch_low_agl_deg"),
        "takeoff_max_pitch_on_ground_deg": ft.get("takeoff_max_pitch_on_ground_deg"),
        "tail_strike_detected": bool(_ts_inc is not None),
        "tail_strike_phase": str(_ts_inc.get("phase") or "") if _ts_inc else "",
        "tail_strike_pitch_deg": _ts_inc.get("pitch_deg") if _ts_inc else None,
        "tail_strike_limit_deg": _ts_inc.get("limit_deg") if _ts_inc else None,
        "wingtip_scrape_detected": bool(_ws_inc is not None),
        "wingtip_limit_deg": _ws_inc.get("limit_deg") if _ws_inc else None,
        "tail_strike_calibration_v2": True,
        "rollout_max_centerline_m": ft.get("rollout_max_centerline_m"),
        "rollout_max_cl_gs_kt": ft.get("rollout_max_cl_gs_kt"),
        "runway_geometry_available": rwy_geom_ok,
        "matched_runway_ident": ft.get("matched_runway_ident") if rwy_geom_ok else None,
        "matched_runway_length_m": ft.get("matched_runway_length_m") if rwy_geom_ok else None,
        "centerline_m": round(cl_m, 2) if cl_m is not None else None,
        "centerline_side": ft.get("centerline_side") if rwy_geom_ok else None,
        "tdz_pct": round(tdz_pct, 1) if tdz_pct is not None else None,
        "tdz_class": tdz_class or None,
        "stabilized_1000ft": stab_1000,
        "unstabilized_reasons": list(ft.get("unstabilized_reasons") or []),
        "glidepath_deviation": bool(glidepath_dev_only),
        "go_arounds": airborne_go_arounds,
        "airborne_go_arounds": airborne_go_arounds,
        "good_decision_go_around": good_ga,
        "good_ga_pts_bonus": good_ga_pts_bonus,
        "balked_landings": balked_landings,
        "balked_landing_count": len(balked_landings),
        "balked_landing_pts_delta": balked_landing_pts_delta,
        "balked_landing_hard": balked_landing_hard,
        "max_crosswind_kt": round(xwind_kt, 1),
        "arr_delay_min": int(arr_delta_min) if arr_delta_min is not None else None,
        "effective_otp_delta_min": round(eff_delta, 1) if eff_delta is not None else None,
        "fuel_reserve_ok": fuel_reserve_ok,
        "gate_in_fuel_kg": round(float(fuel_kg), 1) if (fuel_kg is not None and float(fuel_kg) > 0) else None,
        "min_reserve_kg": round(min_res_kg, 1),
        "incidents": debrief_bundle["incidents"],
        "foqa_debrief": debrief_bundle,
        "subscores": {
            "otp": round(otp_score, 1),
            "attitude": round(att_score, 1),
            "touchdown_braking": round(td_brk_score, 1),
        },
    }


def _safe_float_opt(val: Any) -> Optional[float]:
    if val is None or val == "":
        return None
    try:
        f = float(val)
        return f if (f == f) else None
    except (TypeError, ValueError):
        return None


def detect_structural_incidents(flight: Dict[str, Any]) -> List[Dict[str, Any]]:
    """
    Mini-Batch 15V: Detects simulated structural / operational incidents from live FOQA
    telemetry or retroactively from persisted SQLite flight rows + foqa_details_json.
    """
    if not isinstance(flight, dict):
        return []
    det: Dict[str, Any] = {}
    raw_det = flight.get("foqa_details_json")
    if isinstance(raw_det, str) and raw_det.strip():
        try:
            import json as _json
            parsed = _json.loads(raw_det)
            if isinstance(parsed, dict):
                det = parsed
        except Exception:
            det = {}
    elif isinstance(flight.get("foqa_details"), dict):
        det = flight["foqa_details"]

    def _pick(*keys):
        for k in keys:
            if flight.get(k) is not None:
                return flight.get(k)
            if det.get(k) is not None:
                return det.get(k)
        return None

    td_fpm = _safe_float_opt(_pick("touchdown_fpm"))
    td_g = _safe_float_opt(_pick("touchdown_g"))
    td_pitch = _safe_float_opt(_pick("touchdown_pitch_deg"))
    to_pitch = _safe_float_opt(_pick("takeoff_max_pitch_low_agl_deg"))
    td_bank = _safe_float_opt(_pick("touchdown_bank_deg"))
    cl_m = _safe_float_opt(_pick("centerline_m", "centerline_offset_m"))
    roll_cl_m = _safe_float_opt(_pick("rollout_max_centerline_m"))
    roll_gs = _safe_float_opt(_pick("rollout_max_cl_gs_kt", "rollout_gs_kt"))
    tdz_pct = _safe_float_opt(_pick("tdz_pct"))

    tail_flag = bool(_pick("tail_strike_detected"))
    wing_flag = bool(_pick("wingtip_scrape_detected"))
    exc_flag = bool(_pick("runway_excursion_detected"))

    incidents: List[Dict[str, Any]] = []

    # 1. Landing Gear Structural Overload / Collapse (strict hierarchy: collapse > hard inspection)
    abs_fpm = abs(td_fpm) if td_fpm is not None else None
    is_collapse = bool((abs_fpm is not None and abs_fpm >= 650.0) or (td_g is not None and td_g >= 2.60))
    is_hard_insp = bool(
        not is_collapse
        and ((abs_fpm is not None and 450.0 <= abs_fpm < 650.0) or (td_g is not None and 2.00 <= td_g < 2.60))
    )
    if is_collapse:
        metric_str = f"-{int(round(abs_fpm))} fpm" if (abs_fpm is not None and abs_fpm >= 650.0) else f"{td_g:.2f}G"
        incidents.append({
            "code": "GEAR_COLLAPSE",
            "label": "GEAR COLLAPSE (SIMULATED)",
            "severity": "critical",
            "detail": f"{metric_str} impact exceeded airframe structural limits",
        })
    elif is_hard_insp:
        metric_str = f"-{int(round(abs_fpm))} fpm" if (abs_fpm is not None and abs_fpm >= 450.0) else f"{td_g:.2f}G"
        incidents.append({
            "code": "HARD_LANDING_INSPECTION",
            "label": "HARD LANDING INSPECTION",
            "severity": "warning",
            "detail": f"{metric_str} heavy impact (mandatory maintenance gear inspection)",
        })

    # 2. Tail Strike (v2.0.1 airframe-calibrated limits: compressed gear on runway vs extended at liftoff)
    ac_icao = str(_pick("aircraft_icao") or "").strip().upper()
    ac_title = str(_pick("aircraft_title") or "").strip()
    limits = _resolve_clearance_limits(ac_icao, ac_title)
    lim_comp = float(limits["tail_compressed_deg"])
    lim_ext = float(limits["tail_extended_deg"])
    lim_bank = float(limits["wingtip_bank_deg"])
    prof_key = str(limits.get("profile_key") or "DEFAULT")

    to_ground_pitch = _safe_float_opt(_pick("takeoff_max_pitch_on_ground_deg"))
    stored_ts_phase = str(_pick("tail_strike_phase") or "").strip().upper()
    stored_ts_pitch = _safe_float_opt(_pick("tail_strike_pitch_deg"))
    stored_ts_limit = _safe_float_opt(_pick("tail_strike_limit_deg"))
    is_v2_cal = bool(_pick("tail_strike_calibration_v2")) or (stored_ts_limit is not None)

    ts_triggered = False
    ts_phase = ""
    ts_pitch = None
    ts_limit = None

    # Candidate pitch exceedances (ordered by margin above real airframe limit)
    ts_candidates: List[tuple] = []
    if td_pitch is not None and td_pitch >= lim_comp:
        ts_candidates.append((td_pitch - lim_comp, "LANDING", td_pitch, lim_comp))
    if to_ground_pitch is not None and to_ground_pitch >= lim_comp:
        ts_candidates.append((to_ground_pitch - lim_comp, "TAKEOFF", to_ground_pitch, lim_comp))
    elif to_pitch is not None and to_pitch >= lim_ext:
        ts_candidates.append((to_pitch - lim_ext, "TAKEOFF", to_pitch, lim_ext))

    if is_v2_cal and tail_flag:
        ts_triggered = True
        if stored_ts_pitch is not None and stored_ts_limit is not None:
            ts_phase = stored_ts_phase or ("LANDING" if (td_pitch is not None and td_pitch >= lim_comp) else "TAKEOFF")
            ts_pitch = stored_ts_pitch
            ts_limit = stored_ts_limit
        elif ts_candidates:
            ts_candidates.sort(key=lambda x: x[0], reverse=True)
            _, ts_phase, ts_pitch, ts_limit = ts_candidates[0]
        else:
            ts_phase = stored_ts_phase
            ts_pitch = stored_ts_pitch if stored_ts_pitch is not None else (td_pitch if td_pitch is not None else to_pitch)
            ts_limit = stored_ts_limit if stored_ts_limit is not None else lim_comp
    elif ts_candidates:
        ts_triggered = True
        ts_candidates.sort(key=lambda x: x[0], reverse=True)
        _, ts_phase, ts_pitch, ts_limit = ts_candidates[0]
    elif tail_flag and not is_v2_cal and td_pitch is None and to_pitch is None and to_ground_pitch is None:
        # Legacy flag with zero pitch telemetry available to refute it
        ts_triggered = True
        ts_phase = stored_ts_phase
        ts_limit = lim_comp

    if ts_triggered:
        p_txt = f"{ts_pitch:.1f}\u00b0 nose-up" if ts_pitch is not None else "excessive nose-up attitude"
        phase_txt = (
            "during takeoff rotation"
            if ts_phase == "TAKEOFF"
            else ("at touchdown" if ts_phase == "LANDING" else "near surface")
        )
        lim_lbl = f" ({prof_key} limit {ts_limit:.1f}\u00b0)" if (ts_limit is not None and prof_key != "DEFAULT") else (f" (limit {ts_limit:.1f}\u00b0)" if ts_limit is not None else "")
        incidents.append({
            "code": "TAIL_STRIKE",
            "label": "TAIL STRIKE",
            "severity": "critical",
            "phase": ts_phase,
            "pitch_deg": round(float(ts_pitch), 1) if ts_pitch is not None else None,
            "limit_deg": round(float(ts_limit), 1) if ts_limit is not None else None,
            "profile": prof_key,
            "detail": f"{p_txt} {phase_txt} exceeded tail clearance{lim_lbl}",
        })

    # 3. Wingtip / Engine Pod Scrape (v2.0.1 airframe-calibrated bank limit at touchdown)
    bank_exceeds = bool(td_bank is not None and abs(td_bank) >= lim_bank)
    wing_triggered = bool(bank_exceeds or (is_v2_cal and wing_flag) or (wing_flag and not is_v2_cal and td_bank is None))
    if wing_triggered:
        b_txt = f"{abs(td_bank):.1f}\u00b0 bank" if td_bank is not None else "excessive bank"
        incidents.append({
            "code": "WINGTIP_POD_SCRAPE",
            "label": "WINGTIP / POD SCRAPE",
            "severity": "critical",
            "bank_deg": round(abs(float(td_bank)), 1) if td_bank is not None else None,
            "limit_deg": round(float(lim_bank), 1),
            "detail": f"{b_txt} at touchdown risked nacelle / wingtip contact (limit {lim_bank:.1f}\u00b0)",
        })

    # 4. Runway Excursion (> 22 m lateral deviation during high-speed rollout > 40 kt, or overrun > 100%)
    eff_cl = max((v for v in (roll_cl_m, cl_m) if v is not None), default=None)
    high_speed_ok = (roll_gs is None) or (roll_gs > 40.0)
    is_excursion = bool(
        exc_flag
        or (eff_cl is not None and eff_cl > 22.0 and high_speed_ok)
        or (tdz_pct is not None and tdz_pct > 100.0)
    )
    if is_excursion:
        if tdz_pct is not None and tdz_pct > 100.0:
            e_txt = f"runway overrun past departure threshold ({int(round(tdz_pct))}%)"
        elif eff_cl is not None:
            gs_part = f" at {int(round(roll_gs))} kt" if roll_gs is not None else ""
            e_txt = f"{eff_cl:.1f}m off centerline{gs_part} during rollout"
        else:
            e_txt = "aircraft departed paved runway surface during rollout"
        incidents.append({
            "code": "RUNWAY_EXCURSION",
            "label": "RUNWAY EXCURSION",
            "severity": "critical",
            "detail": e_txt,
        })

    return incidents


def generate_foqa_debrief(flight: Dict[str, Any]) -> Dict[str, Any]:
    """
    Mini-Batch 15V: Deterministic English FOQA narrative debrief generator (2-3 crisp sentences)
    working BOTH for live Gate IN completions AND retroactively on already-logged SQLite flights.
    """
    if not isinstance(flight, dict):
        return {"incidents": [], "severity": "blue", "narrative": "Flight recorded in Pilot Hub."}

    det: Dict[str, Any] = {}
    raw_det = flight.get("foqa_details_json")
    if isinstance(raw_det, str) and raw_det.strip():
        try:
            import json as _json
            parsed = _json.loads(raw_det)
            if isinstance(parsed, dict):
                det = parsed
        except Exception:
            det = {}
    elif isinstance(flight.get("foqa_details"), dict):
        det = flight["foqa_details"]

    def _pick(*keys):
        for k in keys:
            if flight.get(k) is not None:
                return flight.get(k)
            if det.get(k) is not None:
                return det.get(k)
        return None

    incidents = detect_structural_incidents(flight)
    inc_by_code = {i["code"]: i for i in incidents}

    raw_arr_icao = str(_pick("arr_icao") or "").strip().upper()
    arr_icao = raw_arr_icao if (raw_arr_icao and raw_arr_icao != "DESTINATION") else "the arrival airport"
    td_fpm = _safe_float_opt(_pick("touchdown_fpm"))
    has_td_telem = bool(td_fpm is not None and td_fpm < 0.0)
    abs_fpm = abs(td_fpm) if has_td_telem else None
    td_g = _safe_float_opt(_pick("touchdown_g"))
    cl_m = _safe_float_opt(_pick("centerline_m", "centerline_offset_m"))
    roll_cl_m = _safe_float_opt(_pick("rollout_max_centerline_m"))
    td_pitch = _safe_float_opt(_pick("touchdown_pitch_deg", "takeoff_max_pitch_low_agl_deg"))
    td_bank = _safe_float_opt(_pick("touchdown_bank_deg"))
    xwind_kt = _safe_float_opt(_pick("max_crosswind_kt", "final_max_crosswind_kt")) or 0.0
    delay_min = _safe_float_opt(_pick("arr_delay_min", "punctuality_delta_min"))
    cab_pct = _safe_float_opt(_pick("cabin_comfort_score"))
    leg_grade = str(_pick("leg_grade") or "").strip().upper()
    stab_raw = _pick("stabilized_1000ft")
    is_unstab = (stab_raw is False or stab_raw == 0)
    diverted = bool(_pick("diverted"))

    balked_list = _pick("balked_landings") or []
    if not isinstance(balked_list, list):
        balked_list = []
    airborne_ga = int(_pick("airborne_go_arounds", "go_arounds") or 0)

    sentences: List[str] = []
    primary_code = None

    # Sentence 1: Primary Arrival / Structural Incident Headline
    if "GEAR_COLLAPSE" in inc_by_code:
        primary_code = "GEAR_COLLAPSE"
        val_txt = f"-{int(round(abs_fpm))} fpm" if (abs_fpm is not None and abs_fpm >= 650.0) else f"{td_g:.2f}G"
        sentences.append(
            f"At {val_txt} into {arr_icao}, the airframe exceeded structural design limits; in real life, you would have collapsed the main landing gear on the runway."
        )
    elif "HARD_LANDING_INSPECTION" in inc_by_code:
        primary_code = "HARD_LANDING_INSPECTION"
        val_txt = f"-{int(round(abs_fpm))} fpm" if (abs_fpm is not None and abs_fpm >= 450.0) else f"{td_g:.2f}G"
        sentences.append(
            f"Touchdown at {val_txt} into {arr_icao} pushed the main gear past hard-landing limits; maintenance will be pulling the bird off the line for a mandatory gear inspection."
        )
    elif "TAIL_STRIKE" in inc_by_code:
        primary_code = "TAIL_STRIKE"
        ts_inc = inc_by_code["TAIL_STRIKE"]
        ts_pitch = _safe_float_opt(ts_inc.get("pitch_deg"))
        ts_limit = _safe_float_opt(ts_inc.get("limit_deg"))
        ts_phase = str(ts_inc.get("phase") or "").strip().upper()
        if ts_pitch is not None and ts_limit is not None:
            p_txt = f" ({ts_pitch:.1f}\u00b0 nose-up vs {ts_limit:.1f}\u00b0 limit)"
        elif ts_pitch is not None:
            p_txt = f" ({ts_pitch:.1f}\u00b0 nose-up)"
        else:
            p_txt = ""
        if ts_phase == "TAKEOFF":
            sentences.append(
                f"Excessive pitch attitude during takeoff rotation{p_txt} triggered a simulated tail strike; expect a full aft-fuselage structural inspection before this jet returns to service."
            )
        elif ts_phase == "LANDING":
            sentences.append(
                f"Excessive pitch attitude at touchdown into {arr_icao}{p_txt} triggered a simulated tail strike; expect a full aft-fuselage structural inspection before this jet returns to service."
            )
        else:
            sentences.append(
                f"Excessive pitch attitude{p_txt} near the runway triggered a simulated tail strike; expect a full aft-fuselage structural inspection before this jet returns to service."
            )
    elif "WINGTIP_POD_SCRAPE" in inc_by_code:
        primary_code = "WINGTIP_POD_SCRAPE"
        b_txt = f"{abs(td_bank):.1f}\u00b0 of bank" if td_bank is not None else "excessive bank"
        sentences.append(
            f"Touching down at {arr_icao} with {b_txt} scraped the wingtip or engine nacelle along the tarmac; maintenance will need to inspect the lower cowling and wing structure."
        )
    elif "RUNWAY_EXCURSION" in inc_by_code:
        primary_code = "RUNWAY_EXCURSION"
        eff_cl = max((v for v in (roll_cl_m, cl_m) if v is not None), default=None)
        if eff_cl is not None and eff_cl > 22.0:
            sentences.append(
                f"Lateral deviation reached {eff_cl:.1f}m off centerline during rollout at {arr_icao}, sending the aircraft off the paved surface in a simulated runway excursion."
            )
        else:
            sentences.append(
                f"Rollout at {arr_icao} exceeded available runway boundaries in a simulated runway excursion; review braking and touchdown point planning."
            )
    elif diverted:
        if abs_fpm is not None:
            cl_phrase = f" ({cl_m:.1f}m off centerline)" if cl_m is not None else ""
            td_adj = "firm" if abs_fpm >= 250.0 else "controlled"
            sentences.append(
                f"Diverted to alternate {arr_icao} with a {td_adj} -{int(round(abs_fpm))} fpm touchdown{cl_phrase} and safe rollout."
            )
        else:
            sentences.append(
                f"Diverted to alternate {arr_icao}; touchdown telemetry was not captured for approach grading."
            )
    elif abs_fpm is not None and abs_fpm < 180.0 and not is_unstab and leg_grade in ("S", "A", ""):
        cl_phrase = f" right on centerline ({cl_m:.1f}m)" if (cl_m is not None and cl_m <= 3.5) else ""
        sentences.append(
            f"Textbook stabilized approach into {arr_icao} with a smooth -{int(round(abs_fpm))} fpm touchdown{cl_phrase}; passengers barely felt the wheels kiss the tarmac."
        )
    elif abs_fpm is not None and abs_fpm >= 250.0:
        sentences.append(
            f"Firm -{int(round(abs_fpm))} fpm arrival into {arr_icao} stayed within structural limits, though the cabin definitely felt the runway contact."
        )
    elif abs_fpm is not None:
        cl_phrase = f" ({cl_m:.1f}m off centerline)" if cl_m is not None else ""
        sentences.append(
            f"Composed arrival into {arr_icao} with a solid -{int(round(abs_fpm))} fpm touchdown{cl_phrase} and controlled rollout."
        )
    else:
        sentences.append(
            f"Flight into {arr_icao} recorded without touchdown telemetry; approach and landing grading unavailable."
        )

    # Sentence 2: Secondary structural incidents OR Balked Landing / Go-Around / Stabilization / Crosswind
    other_incs = [i["label"] for i in incidents if i["code"] != primary_code]
    if other_incs:
        sentences.append(f"Additional structural alerts flagged on this sector: {', '.join(other_incs)}.")
    elif balked_list:
        b0 = balked_list[0] if isinstance(balked_list[0], dict) else {}
        b_fpm = _safe_float_opt(b0.get("fpm"))
        b_txt = f" (-{int(round(abs(b_fpm)))} fpm on Attempt #1)" if b_fpm is not None else " on Attempt #1"
        sentences.append(
            f"An earlier balked landing{b_txt} forced a touch-and-go circuit before you recovered on Attempt #{len(balked_list) + 1}."
        )
    elif airborne_ga > 0:
        sentences.append(
            "Disciplined airmanship calling an airborne go-around rather than forcing an unstabilized landing."
        )
    elif is_unstab:
        sentences.append(
            "The approach was unstabilized passing 1,000 ft RA; next time, don't hesitate to throw it away and go around."
        )
    elif xwind_kt >= 12.0:
        sentences.append(
            f"You handled a stiff {int(round(xwind_kt))} kt crosswind cleanly all the way through the flare."
        )

    # Sentence 3: Punctuality / Cabin Wrap-Up (keep total strictly 2-3 sentences)
    if len(sentences) < 3:
        if diverted:
            sentences.append("Diverting to the alternate kept flight safety first despite the schedule disruption.")
        elif abs_fpm is None:
            if len(sentences) < 2:
                sentences.append("Partial flight telemetry archived in Pilot Hub without landing rate confirmation.")
        elif delay_min is not None and delay_min > 15.0:
            sentences.append(f"Gate arrival ran +{int(round(delay_min))} min behind schedule, leaving margin to tighten cruise or turnaround pacing.")
        elif delay_min is not None and delay_min <= -5.0:
            sentences.append(f"Block arrival beat schedule by {int(round(abs(delay_min)))} min for a crisp on-time turnaround.")
        elif len(sentences) < 2:
            if cab_pct is not None and cab_pct >= 90.0:
                sentences.append(f"Right on schedule at the gate with smooth {int(round(cab_pct))}% cabin comfort from pushback to shutdown.")
            else:
                sentences.append("Arrived on schedule at the gate with full flight telemetry archived.")

    has_crit = any(i["severity"] == "critical" for i in incidents)
    has_warn = any(i["severity"] == "warning" for i in incidents) or bool(balked_list) or is_unstab
    if has_crit:
        sev = "critical"
    elif has_warn:
        sev = "warning"
    elif (not diverted) and abs_fpm is not None and leg_grade in ("S", "A") and abs_fpm < 200.0:
        sev = "emerald"
    else:
        sev = "blue"

    return {
        "incidents": incidents,
        "severity": sev,
        "narrative": " ".join(sentences[:3]),
    }


def evaluate_rotation_duty(
    completed_leg_results: List[Dict[str, Any]],
    planned_legs_count: int = 1,
    is_finalized_incomplete: bool = False,
) -> Dict[str, Any]:
    """
    Evaluates multi-leg rotation duty performance:
      - Full rotation completed (completed == planned):
          avg_leg_score + commitment bonus (+0 / +3 / +6 / +9 pts, cap 100%), unlocks S/A grade.
      - Incomplete / discarded rotation (0 < completed < planned & finalized):
          avg_leg_score * (0.65 + 0.35 * (completed / planned)), grade capped at B, 0 bonus.
    """
    planned = max(1, min(4, int(planned_legs_count or 1)))
    valid_legs = [r for r in (completed_leg_results or []) if isinstance(r, dict) and r.get("leg_score") is not None]
    completed = len(valid_legs)

    if completed == 0:
        return {
            "planned_legs": planned,
            "completed_legs": 0,
            "duty_status": "ACTIVE",
            "avg_leg_score": None,
            "avg_cabin_score": None,
            "completion_bonus": 0.0,
            "duty_score": None,
            "duty_grade": "",
            "per_leg_scores": [],
        }

    avg_leg = round(sum(float(r["leg_score"]) for r in valid_legs) / completed, 1)
    cabin_vals = [float(r["cabin_comfort_score"]) for r in valid_legs if r.get("cabin_comfort_score") is not None]
    avg_cabin = round(sum(cabin_vals) / len(cabin_vals), 1) if cabin_vals else None

    per_leg = [
        {
            "leg_index": int(r.get("leg_index", idx)),
            "leg_score": round(float(r["leg_score"]), 1),
            "leg_grade": str(r.get("leg_grade") or score_to_grade(r["leg_score"])),
            "cabin_comfort_score": round(float(r["cabin_comfort_score"]), 1) if r.get("cabin_comfort_score") is not None else None,
        }
        for idx, r in enumerate(valid_legs)
    ]

    if completed >= planned:
        bonus = float(COMPLETION_BONUS_BY_LEGS.get(planned, 9.0))
        duty_score = round(min(100.0, avg_leg + bonus), 1)
        duty_grade = score_to_grade(duty_score)
        duty_status = "COMPLETE"
    elif is_finalized_incomplete:
        bonus = 0.0
        ratio = completed / float(planned)
        duty_score = round(max(0.0, min(100.0, avg_leg * (0.65 + 0.35 * ratio))), 1)
        duty_grade = score_to_grade(duty_score, max_grade="B")
        duty_status = "INCOMPLETE"
    else:
        bonus = 0.0
        duty_score = avg_leg
        duty_grade = score_to_grade(duty_score)
        duty_status = "ACTIVE"

    return {
        "planned_legs": planned,
        "completed_legs": completed,
        "duty_status": duty_status,
        "avg_leg_score": avg_leg,
        "avg_cabin_score": avg_cabin,
        "completion_bonus": bonus,
        "duty_score": duty_score,
        "duty_grade": duty_grade,
        "per_leg_scores": per_leg,
    }


# ==============================================================================
# MINI-BATCH 15P: POST-FLIGHT CONTEXTUAL TAG CHALLENGE EVALUATION (PASSED / FAILED)
# ==============================================================================

def _parse_metar_challenge_flags(wx: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    out = {
        "cat": "VFR",
        "wind_kt": 0.0,
        "gust_kt": 0.0,
        "xwind_kt": 0.0,
        "low_vis": False,
        "tsra": False,
        "snow_icing": False,
    }
    if not isinstance(wx, dict):
        return out
    import re
    cat = str(wx.get("flight_category") or "").strip().upper()
    badge = str(wx.get("weather_badge") or "").strip().upper()
    if not cat:
        cat = "IFR" if badge == "BAD_IFR" else ("MVFR" if badge == "MVFR" else "VFR")
    out["cat"] = cat
    for k_src, k_dst in (("wind_kts", "wind_kt"), ("wind_gust_kts", "gust_kt"), ("max_crosswind_kts", "xwind_kt")):
        try:
            out[k_dst] = float(wx.get(k_src) or 0.0)
        except (TypeError, ValueError):
            out[k_dst] = 0.0
    vis_sm = wx.get("vis_sm")
    if vis_sm is not None:
        try:
            if float(vis_sm) < 0.932:
                out["low_vis"] = True
        except (TypeError, ValueError):
            pass
    wx_str = str(wx.get("wx_string") or "").strip().upper()
    raw_main = str(wx.get("raw_metar") or "").strip().upper().split(" RMK ")[0]
    probe = f" {wx_str} {raw_main} "
    if re.search(r"\s(?:FG|FZFG)\b", probe):
        out["low_vis"] = True
    if re.search(r"(?:\s|[-+])(?:VC)?TS", probe):
        out["tsra"] = True
    if re.search(r"(?:\s|[-+])(?:SH|FZ|BL|DR)?(?:SN|PL|GR|GS|FZRA|FZDZ)", probe):
        out["snow_icing"] = True
    return out


def evaluate_operational_tag_challenges(
    dep_icao: str,
    arr_icao: str,
    foqa_telemetry: Optional[Dict[str, Any]] = None,
    foqa_result: Optional[Dict[str, Any]] = None,
    dep_weather: Optional[Dict[str, Any]] = None,
    arr_weather: Optional[Dict[str, Any]] = None,
    dep_solar_phase: str = "DAY",
    arr_solar_phase: str = "DAY",
    dep_elevation_ft: Optional[float] = None,
    arr_elevation_ft: Optional[float] = None,
    dep_max_rwy_m: Optional[float] = None,
    arr_max_rwy_m: Optional[float] = None,
    weather_tags: Optional[List[str]] = None,
    planned_arr_runway: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Evaluates every active contextual operational briefing tag on the leg at Gate IN
    using live FOQA telemetry + FOQA result into deterministic PASSED (+PTS) or FAILED (-PTS).
    DEP tags are evaluated ONLY on DEP airport & climb telemetry; ARR tags ONLY on ARR & approach/landing.
    """
    import challenging_airports

    dep_ic = str(dep_icao or "").strip().upper()
    arr_ic = str(arr_icao or "").strip().upper()
    ft = dict(foqa_telemetry) if isinstance(foqa_telemetry, dict) else {}
    fr = dict(foqa_result) if isinstance(foqa_result, dict) else {}

    def _fval(key_ft: str, key_fr: Optional[str] = None) -> Optional[float]:
        v = ft.get(key_ft)
        if v is None and key_fr:
            v = fr.get(key_fr)
        if v is None:
            return None
        try:
            return float(v)
        except (TypeError, ValueError):
            return None

    td_fpm = _fval("touchdown_fpm", "touchdown_fpm")
    has_td_telemetry = bool(td_fpm is not None and td_fpm < 0.0)
    abs_fpm = abs(td_fpm) if has_td_telemetry else None
    is_diverted_flight = bool(ft.get("diverted") or fr.get("diverted"))
    cl_m = _fval("centerline_offset_m", "centerline_m")
    td_bank = _fval("touchdown_bank_deg", "touchdown_bank_deg")
    max_bank = float(_fval("low_alt_max_bank_deg") or _fval("max_abs_bank_deg") or 0.0)
    max_pitch_up = float(_fval("max_pitch_up_deg") or 0.0)
    max_brk_g = float(_fval("max_braking_decel_g") or 0.0)
    max_ias_10k = float(_fval("max_ias_below_10k_kt") or 0.0)
    spd_250_viol = bool(ft.get("speed_250_below_10k_violated") or max_ias_10k > 255.0)
    min_vs_500 = _fval("min_vs_below_500ft_fpm")
    min_climb_vs = _fval("min_climb_vs_after_liftoff_fpm")
    stall_warn = bool(ft.get("stall_warning_triggered", False))
    tailstrike_viol = bool(ft.get("tailstrike_pitch_exceeded", False) or max_pitch_up > 22.0)
    dep_overrun = bool(ft.get("runway_overrun_dep", False))
    arr_overrun = bool(ft.get("runway_overrun_arr", False))

    tdz_class = str(ft.get("tdz_class") or fr.get("tdz_class") or "").strip().upper()
    long_ga_missed = bool(ft.get("long_landing_go_around_missed", False))
    good_ga = bool(ft.get("good_decision_go_around") or fr.get("good_decision_go_around", False))
    stab_1000 = ft.get("stabilized_1000ft") if "stabilized_1000ft" in ft else fr.get("stabilized_1000ft")
    unstab_forced = bool(
        ft.get("unstabilized_forced_landing")
        or (stab_1000 is False and not good_ga)
    )
    leg_grade = str(fr.get("leg_grade") or "").strip().upper()

    fpm_txt = f"-{int(round(abs_fpm))} fpm" if abs_fpm is not None else "no touchdown telemetry"
    cl_txt = f", {cl_m:.1f}m CL" if cl_m is not None else ""

    challenges: List[Dict[str, Any]] = []

    def _add(code: str, role: str, icao: str, label: str, short_label: str, passed: bool, pass_pts: int, fail_pts: int, reason: str):
        delta = int(pass_pts) if passed else -abs(int(fail_pts))
        challenges.append({
            "code": code,
            "role": role,
            "icao": icao,
            "label": label,
            "short_label": short_label,
            "passed": bool(passed),
            "status": "PASSED" if passed else "FAILED",
            "pts_delta": delta,
            "outcome_text": f"PASSED +{delta} PTS" if passed else f"FAILED {delta} PTS",
            "reason": reason,
        })

    # 1. DEPARTURE-ONLY AIRPORT TAGS
    for rt in challenging_airports.get_contextual_airport_tags(dep_ic, role="DEP", elevation_ft=dep_elevation_ft, max_runway_m=dep_max_rwy_m):
        code = rt["code"]
        lbl = f"{rt['label']} ({dep_ic})"
        if code in ("TERRAIN_SID", "NOISE_ABATE"):
            fail_bits: List[str] = []
            if spd_250_viol:
                fail_bits.append(f"overspeed >255 KIAS below FL100 ({int(round(max_ias_10k))} kt)" if max_ias_10k > 0 else "overspeed >255 KIAS below FL100")
            if max_bank > 33.0:
                fail_bits.append(f"excessive low-alt bank ({max_bank:.0f} deg)")
            if min_climb_vs is not None and min_climb_vs < -150.0:
                fail_bits.append(f"post-liftoff sink ({int(round(min_climb_vs))} fpm)")
            if fail_bits:
                _add(code, "DEP", dep_ic, lbl, rt["label"], False, 20, 15, "Failed: " + " & ".join(fail_bits))
            else:
                _add(code, "DEP", dep_ic, lbl, rt["label"], True, 20, 15, "Clean climb profile, <=250 KIAS & <=30 deg bank")
        elif code in ("SHORT_RWY_DEP", "HIGH_ALT_DEP"):
            fail_bits = []
            if stall_warn:
                fail_bits.append("stall/alpha protection trigger")
            if tailstrike_viol:
                fail_bits.append(f"excessive rotation pitch ({max_pitch_up:.1f} deg)")
            if dep_overrun:
                fail_bits.append("departure runway overrun")
            if fail_bits:
                _add(code, "DEP", dep_ic, lbl, rt["label"], False, 20, 20, "Failed: " + " & ".join(fail_bits))
            else:
                _add(code, "DEP", dep_ic, lbl, rt["label"], True, 20, 20, "Clean rotation & safe climb liftoff within envelope")

    # 2. ARRIVAL-ONLY AIRPORT TAGS (Mini-Batch 17B: STRICTLY requires valid touchdown_fpm telemetry; NEVER award PASSED with None!)
    # Runway-aware evaluation: prefer actual landed runway (foqa_telemetry.matched_runway_ident) so any runway change
    # in flight (e.g. LFRB 07R -> ILS 25L, or vice versa) is evaluated on the exact runway flown; fallback to SimBrief dest_rwy.
    if has_td_telemetry and not is_diverted_flight:
        actual_landed_rwy = str(
            ft.get("matched_runway_ident")
            or fr.get("matched_runway_ident")
            or planned_arr_runway
            or ft.get("planned_arr_runway")
            or fr.get("planned_arr_runway")
            or ""
        ).strip().upper()
        eff_arr_rwy_len_m = _fval("matched_runway_length_m", "matched_runway_length_m")
        if eff_arr_rwy_len_m is None or eff_arr_rwy_len_m <= 0.0:
            eff_arr_rwy_len_m = arr_max_rwy_m
        unstab_reasons_raw = list(ft.get("unstabilized_reasons") or fr.get("unstabilized_reasons") or [])
        _reason_map = {
            "GEAR_NOT_DOWN": "gear not down",
            "FLAPS_NOT_LANDING": "flaps not in landing config",
            "HIGH_SINK_RATE": "high sink rate",
            "FAST_APPROACH": "excessive approach speed",
            "EXCESSIVE_BANK": "excessive bank on final",
            "GLIDEPATH_DEV": "glidepath deviation",
        }
        unstab_human = ", ".join(_reason_map.get(str(r).upper(), str(r).lower().replace("_", " ")) for r in unstab_reasons_raw if r)
        for rt in challenging_airports.get_contextual_airport_tags(
            arr_ic,
            role="ARR",
            elevation_ft=arr_elevation_ft,
            max_runway_m=eff_arr_rwy_len_m,
            active_runway=actual_landed_rwy or None,
        ):
            code = rt["code"]
            rt_rwy = str(rt.get("runway") or "").strip().upper()
            base_short = "CAT C BRIEF" if code == "CAT_C_BRIEF" else ("CAT B / TECH APP" if code == "CAT_B_TECH_APP" else rt["label"])
            lbl = f"{base_short} ({arr_ic} {rt_rwy})" if rt_rwy else f"{rt['label']} ({arr_ic})"
            if code in ("CAT_C_BRIEF", "CAT_B_TECH_APP", "STEEP_APP"):
                pass_pts = 45 if code == "CAT_C_BRIEF" else 35
                fail_bits = []
                if unstab_forced:
                    fail_bits.append(f"unstabilized approach ({unstab_human})" if unstab_human else "unstabilized approach below 1,000 ft RA")
                if min_vs_500 is not None and min_vs_500 < -1200.0:
                    fail_bits.append(f"excessive sink below 500 ft ({int(round(min_vs_500))} fpm)")
                if abs_fpm is not None and abs_fpm > 380.0:
                    fail_bits.append(f"hard landing -{int(round(abs_fpm))} fpm")
                if tdz_class in ("DEEP_LANDING", "LONG_LANDING", "SHORT_LANDING") or long_ga_missed:
                    tdz_pretty = "deep touchdown" if tdz_class == "DEEP_LANDING" else ("long landing" if (tdz_class == "LONG_LANDING" or long_ga_missed) else "short touchdown")
                    fail_bits.append(tdz_pretty)
                if cl_m is not None and cl_m > 6.0:
                    fail_bits.append(f"off centerline {cl_m:.1f}m")
                if fail_bits:
                    reason_str = "Failed: " + (fail_bits[0][0].upper() + fail_bits[0][1:]) + ((" & " + " & ".join(fail_bits[1:])) if len(fail_bits) > 1 else "")
                    _add(code, "ARR", arr_ic, lbl, rt["label"], False, pass_pts, 20, reason_str)
                else:
                    rwy_ok_txt = f" on Rwy {rt_rwy}" if rt_rwy else ""
                    _add(code, "ARR", arr_ic, lbl, rt["label"], True, pass_pts, 20, f"Stabilized final{rwy_ok_txt}, {fpm_txt}{cl_txt}")
            elif code in ("SHORT_LDG", "HIGH_ALT_LDG"):
                fail_bits = []
                if tdz_class in ("DEEP_LANDING", "LONG_LANDING", "SHORT_LANDING") or long_ga_missed:
                    fail_bits.append("deep landing float" if tdz_class == "DEEP_LANDING" else "touchdown outside zone")
                if max_brk_g > 0.48 or arr_overrun:
                    fail_bits.append("runway excursion" if arr_overrun else f"harsh max-brake rollout ({max_brk_g:.2f}G)")
                if fail_bits:
                    _add(code, "ARR", arr_ic, lbl, rt["label"], False, 25, 20, "Failed: " + " & ".join(fail_bits))
                else:
                    _add(code, "ARR", arr_ic, lbl, rt["label"], True, 25, 20, f"On-target TDZ & controlled rollout ({fpm_txt}{cl_txt})")

    # 3. DYNAMIC WEATHER, WIND & LIGHTING CHALLENGES (Mini-Batch 17B: landing-dependent challenges require valid touchdown_fpm!)
    dep_wx_info = _parse_metar_challenge_flags(dep_weather)
    arr_wx_info = _parse_metar_challenge_flags(arr_weather)
    raw_tag_tokens = {str(t or "").strip().upper() for t in (weather_tags or (ft.get("weather_tags") or []) or (fr.get("weather_tags") or []))}

    live_xw = float(_fval("final_max_crosswind_kt", "max_crosswind_kt") or 0.0)
    live_gust_spread = float(_fval("final_gust_spread_kt") or 0.0)
    top_gust = max(arr_wx_info["gust_kt"], dep_wx_info["gust_kt"])
    top_steady = max(arr_wx_info["wind_kt"], dep_wx_info["wind_kt"], arr_wx_info["xwind_kt"], dep_wx_info["xwind_kt"], live_xw)
    has_gust_tag = bool(
        top_gust >= 25.0
        or live_gust_spread >= 10.0
        or any("GUST" in t or "SHEAR" in t for t in raw_tag_tokens)
    )
    has_xwind_tag = bool(
        top_steady >= 20.0
        or any("XWIND" in t or "CROSSWIND" in t for t in raw_tag_tokens)
    )
    if has_td_telemetry and (has_gust_tag or has_xwind_tag):
        if has_gust_tag:
            kt_val = int(round(max(top_gust, top_steady)))
            w_lbl = f"GUSTY {kt_val}KT" if kt_val > 0 else "GUSTY"
            w_short = "GUSTY"
        else:
            kt_val = int(round(top_steady))
            w_lbl = f"XWIND {kt_val}KT" if kt_val > 0 else "XWIND"
            w_short = "XWIND"
        fail_bits = []
        if cl_m is not None and cl_m > 5.0:
            fail_bits.append(f"off centerline {cl_m:.1f}m")
        if td_bank is not None and abs(td_bank) > 4.0:
            fail_bits.append(f"wing-low touchdown ({abs(td_bank):.1f} deg bank)")
        if abs_fpm is not None and abs_fpm > 400.0:
            fail_bits.append(f"hard landing -{int(round(abs_fpm))} fpm")
        if unstab_forced:
            fail_bits.append("unstabilized approach")
        if fail_bits:
            reason_str = "Failed: " + (fail_bits[0][0].upper() + fail_bits[0][1:]) + ((" & " + " & ".join(fail_bits[1:])) if len(fail_bits) > 1 else "")
            _add("GUSTY_XWIND", "ARR", arr_ic, w_lbl, w_short, False, 25, 15, reason_str)
        else:
            _add("GUSTY_XWIND", "ARR", arr_ic, w_lbl, w_short, True, 25, 15, f"Wings-level tracking, {fpm_txt}{cl_txt}")

    min_vis_m = _fval("final_min_visibility_m")
    low_imc = bool(ft.get("final_low_ceiling_imc", False))
    is_lifr_lowvis = bool(
        arr_wx_info["cat"] == "LIFR"
        or arr_wx_info["low_vis"]
        or (min_vis_m is not None and min_vis_m < 1500.0)
        or any("LIFR" in t or "VIS <1500" in t or "LOW VIS" in t for t in raw_tag_tokens)
    )
    is_ifr = bool(
        not is_lifr_lowvis
        and (arr_wx_info["cat"] == "IFR" or low_imc or any(t == "IFR" or "IMC" in t for t in raw_tag_tokens))
    )
    if has_td_telemetry and (is_lifr_lowvis or is_ifr):
        wx_code = "LOW_VIS" if is_lifr_lowvis else "IFR"
        wx_lbl = ("LIFR / LOW VIS" if arr_wx_info["cat"] == "LIFR" else "LOW VIS") if is_lifr_lowvis else "IFR APPROACH"
        wx_pass = 30 if is_lifr_lowvis else 20
        wx_failed = bool(
            unstab_forced
            or leg_grade in ("D", "F")
            or tdz_class in ("LONG_LANDING", "SHORT_LANDING")
            or (abs_fpm is not None and abs_fpm > 450.0)
        )
        if wx_failed:
            g_lbl = leg_grade or "D"
            reason_str = "Failed: unstabilized approach" if unstab_forced else f"Failed: grade {g_lbl} / {fpm_txt}"
            _add(wx_code, "ARR", arr_ic, f"{wx_lbl} ({arr_ic})", wx_lbl, False, wx_pass, 15, reason_str)
        else:
            _add(wx_code, "ARR", arr_ic, f"{wx_lbl} ({arr_ic})", wx_lbl, True, wx_pass, 15, f"Stabilized precision profile, {fpm_txt}{cl_txt}")

    if has_td_telemetry and (arr_wx_info["tsra"] or dep_wx_info["tsra"]):
        ts_failed = bool(unstab_forced or leg_grade in ("D", "F") or (abs_fpm is not None and abs_fpm > 450.0))
        _add(
            "TSRA", "ARR", arr_ic, f"TSRA / CONVECTIVE ({arr_ic})", "TSRA",
            not ts_failed, 25, 15,
            f"Failed: convective profile compromised ({fpm_txt})" if ts_failed else f"Safe convective arrival, {fpm_txt}{cl_txt}",
        )
    elif has_td_telemetry and (arr_wx_info["snow_icing"] or dep_wx_info["snow_icing"]):
        sn_failed = bool(unstab_forced or leg_grade in ("D", "F") or max_brk_g > 0.48 or (abs_fpm is not None and abs_fpm > 450.0))
        _add(
            "SNOW_ICING", "ARR", arr_ic, f"SNOW / ICING ({arr_ic})", "SNOW / ICING",
            not sn_failed, 25, 15,
            f"Failed: contaminated runway / approach exceedance ({fpm_txt})" if sn_failed else f"Controlled winter landing & rollout, {fpm_txt}{cl_txt}",
        )

    dep_sol = str(dep_solar_phase or "DAY").strip().upper()
    arr_sol = str(arr_solar_phase or "DAY").strip().upper()
    if has_td_telemetry and (arr_sol == "NIGHT" or dep_sol == "NIGHT"):
        night_side = "ARR" if arr_sol == "NIGHT" else "DEP"
        night_ic = arr_ic if night_side == "ARR" else dep_ic
        night_failed = bool(
            unstab_forced
            or leg_grade in ("D", "F")
            or tdz_class in ("LONG_LANDING", "SHORT_LANDING")
            or (abs_fpm is not None and abs_fpm > 450.0)
        )
        _add(
            "NIGHT_OPS", night_side, night_ic, f"NIGHT OPS ({night_ic})", "NIGHT",
            not night_failed, 15, 15,
            f"Failed: {'unstabilized night approach' if unstab_forced else f'rough night touchdown {fpm_txt}'}" if night_failed else f"Stabilized night operations, {fpm_txt}{cl_txt}",
        )

    # 4. BALKED LANDING (TOUCH & GO) PENALTY & PURE AIRBORNE GO-AROUND BONUS (Mini-Batch 16D)
    balked_list = [
        b for b in (ft.get("balked_landings") or fr.get("balked_landings") or [])
        if isinstance(b, dict)
    ]
    airborne_ga_cnt = int(
        ft.get("airborne_go_arounds")
        if ft.get("airborne_go_arounds") is not None
        else (fr.get("airborne_go_arounds") if fr.get("airborne_go_arounds") is not None else (ft.get("go_around_count") or 0))
    )
    if balked_list:
        b0 = balked_list[0]
        worst_b_fpm = max((abs(float(b["fpm"])) for b in balked_list if b.get("fpm") is not None), default=0.0)
        is_hard_b = bool(worst_b_fpm > 450.0 or any(bool(b.get("hard")) for b in balked_list) or fr.get("balked_landing_hard"))
        pen_pts = 25 if is_hard_b else 10
        b0_fpm = f"-{int(round(abs(float(b0['fpm']))))} fpm" if b0.get("fpm") is not None else "runway touch"
        b0_g = f" ({float(b0['g']):.2f}G)" if b0.get("g") is not None else ""
        stress_note = " - mechanical stress" if is_hard_b else ""
        final_attempt_num = len(balked_list) + 1
        reason_b = f"Balked Landing (Attempt #1): {b0_fpm}{b0_g}{stress_note} | Final Touchdown (Attempt #{final_attempt_num}): {fpm_txt}"
        _add(
            "BALKED_LANDING",
            "ARR",
            arr_ic,
            "BALKED LANDING / TOUCH & GO",
            "BALKED LANDING",
            False,
            0,
            pen_pts,
            reason_b,
        )
    if airborne_ga_cnt > 0 and good_ga:
        ga_pts = int(fr.get("good_ga_pts_bonus") or 0)
        if ga_pts <= 0 and bool(ft.get("good_ga_unstable_or_wx") or fr.get("adverse_weather_applied")):
            ga_pts = 15
        if ga_pts > 0:
            _add(
                "GOOD_DECISION_GA",
                "ARR",
                arr_ic,
                "GOOD DECISION: GO-AROUND",
                "GO-AROUND",
                True,
                ga_pts,
                0,
                f"Safe airborne go-around before wheel contact | Final Touchdown: {fpm_txt}",
            )

    net_pts = sum(int(c["pts_delta"]) for c in challenges)
    passed_cnt = sum(1 for c in challenges if c["passed"])
    failed_cnt = len(challenges) - passed_cnt
    return {
        "challenges": challenges,
        "net_pts": net_pts,
        "passed_count": passed_cnt,
        "failed_count": failed_cnt,
    }
