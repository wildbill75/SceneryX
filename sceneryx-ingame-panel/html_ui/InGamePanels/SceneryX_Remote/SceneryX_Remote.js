// =========================================================
// SceneryX MSFS In-Game Toolbar Panel - Resilient Controller
// =========================================================

if (typeof TemplateElement === "undefined") {
    window.TemplateElement = HTMLElement;
}
window.__scxPanelActive = false;

class IngamePanelSceneryX extends TemplateElement {
    constructor() {
        super(...arguments);
        this.ingameUi = null;
    }

    connectedCallback() {
        super.connectedCallback();
        this.ingameUi = this.querySelector("ingame-ui");
        let mainDisp = this.querySelector("#MainDisplay");
        if (mainDisp) mainDisp.classList.add("hidden");
        let footer = this.querySelector("#Footer");
        if (footer) footer.classList.add("hidden");
        if (this.ingameUi) {
            this.ingameUi.classList.remove("minimized");
            if (!this.ingameUi.getAttribute("title") || this.ingameUi.getAttribute("title") === "null") {
                this.ingameUi.setAttribute("title", "SCENERY X");
            }
            if (this.ingameUi.getAttribute("resize") !== "both") {
                this.ingameUi.setAttribute("resize", "both");
            }
            if (this.ingameUi.getAttribute("content-fit") !== "true") {
                this.ingameUi.setAttribute("content-fit", "true");
            }
            this.ingameUi.addEventListener("panelActive", function () {
                window.__scxPanelActive = true;
                // Immediately reset any suspended XHR and reconnect telemetry on panel reopen
                if (typeof window.__scxPollTelemetry === "function") {
                    try { window.__scxPollTelemetry(true); } catch (e) {}
                }
                // MSFS 2024 Both-axis resize (prop 9=3, resize="both") + discrete full-content height fit on panel open
                if (typeof window.sceneryxFitMsfsHeight === "function") {
                    window.sceneryxFitMsfsHeight("panelActive");
                    setTimeout(function () {
                        if (window.__scxPanelActive && typeof window.sceneryxFitMsfsHeight === "function") {
                            window.sceneryxFitMsfsHeight("panelActiveSettled");
                        }
                    }, 120);
                }
            });
            this.ingameUi.addEventListener("panelInactive", function () {
                window.__scxPanelActive = false;
                if (typeof window.__scxAbortTelemetryXhr === "function") {
                    try { window.__scxAbortTelemetryXhr(); } catch (e) {}
                }
            });
        }
    }
}
if (!window.customElements.get("ingamepanel-sceneryx")) {
    window.customElements.define("ingamepanel-sceneryx", IngamePanelSceneryX);
}
if (typeof checkAutoload === "function") {
    checkAutoload();
}

(function () {
    const API_BASE = "http://127.0.0.1:8383/api";
    const POLL_INTERVAL_MS = 1200;
    const MAX_HISTORY_POINTS = 30;

    let currentLang = "en";
    const PANEL_I18N = {
        en: {
            offline_title: "Please launch Scenery X",
            offline_sub: "Waiting for local telemetry bridge (127.0.0.1:8383)...",
            live_gfx_btn: "LIVE GRAPHICS",
            live_gfx_btn_tip: "Open / close live graphics quick settings drawer",
            pinned_pills_tip: "Pinned graphics settings currently active in MSFS",
            lbl_max_fps: "Max FPS",
            lbl_clouds: "Clouds",
            lbl_precaching: "Pre-Caching",
            lbl_terrain_shadows: "Terrain Shadows",
            lbl_buildings: "Buildings",
            lbl_trees: "Trees",
            lbl_plants: "Plants",
            lbl_grass: "Grass",
            row_tip_max_fps: "Maximum frame rate target in MSFS",
            row_tip_clouds: "Volumetric Clouds quality in MSFS",
            row_tip_precaching: "Off-Screen Terrain Pre-Caching quality in MSFS",
            row_tip_terrain_shadows: "Terrain Shadows resolution in MSFS",
            row_tip_buildings: "Buildings rendering quality in MSFS",
            row_tip_trees: "Trees rendering quality in MSFS",
            row_tip_plants: "Plants rendering quality in MSFS",
            row_tip_grass: "Grass and bushes rendering quality in MSFS",
            input_fps_tip: "Enter custom Max FPS target (15-240) or select OFF",
            presets_fps_tip: "Select from standard Max FPS presets",
            fps_off_opt: "OFF (Unlimited)",
            pin_tip: "Pin / Unpin from header bar (Max 5)",
            reset_profile_prefix: "Reset to Active Profile",
            pinned_count_label: "PINNED :",
            pinned_count_tip: "Number of graphics settings pinned to the top bar (maximum 5)",
            max_pins_reached: "MAX 5 PINS REACHED",
            apply_btn: "APPLY",
            apply_dirty_btn: "APPLY *",
            applied_btn: "APPLIED",
            apply_btn_tip: "Write modified graphics settings directly into MSFS memory",
            q_low: "Low",
            q_med: "Medium",
            q_high: "High",
            q_ultra: "Ultra",
            q_off: "Off",
            pill_max_fps: "Max FPS",
            pill_clouds: "Clouds",
            pill_precaching: "Pre-Cache",
            pill_terrain_shadows: "Terr. Shd",
            pill_buildings: "Buildings",
            pill_trees: "Trees",
            pill_plants: "Plants",
            pill_grass: "Grass",
            sec_flight_schedule: "FLIGHT & SCHEDULE",
            sec_live_gfx: "LIVE GRAPHICS",
            sec_smart_lod: "SMART LOD OPTIMIZER",
            sec_smart_lod_tip: "Dynamic real-time TLOD and OLOD regulation based on altitude and frame rate",
            toggle_smart_lod_tip: "Enable / disable automatic Smart LOD regulation",
            autofps_lock_msg: "Managed by external AutoFPS",
            autofps_lock_tip: "External AutoFPS process detected - SceneryX Smart LOD is locked to prevent memory conflicts",
            tlod_title_tip: "Terrain Level of Detail (0-400) - controls terrain mesh and texture draw distance",
            tlod_badge_tip: "Current TLOD regulation mode (AUTO = regulated by SceneryX, MAN = manual override). Click to reset to profile.",
            olod_title_tip: "Objects Level of Detail (0-300) - controls buildings and airport clutter draw distance",
            olod_badge_tip: "Current OLOD regulation mode (AUTO = regulated by SceneryX, MAN = manual override). Click to reset to profile.",
            floor_lbl: "Floor :",
            cruise_lbl: "Cruise :",
            alt_lbl: "Alt :",
            floor_tip_tlod: "Minimum TLOD on the ground and below transition altitude",
            cruise_tip_tlod: "Target TLOD at or above transition altitude",
            alt_tip_tlod: "Transition altitude (in feet AGL) where TLOD reaches Cruise target",
            floor_tip_olod: "Minimum OLOD on the ground and below transition altitude",
            cruise_tip_olod: "Target OLOD at or above transition altitude",
            alt_tip_olod: "Transition altitude (in feet AGL) where OLOD reaches Cruise target",
            alt_down_tip: "Decrease transition altitude (-100 ft, Shift+Click: -500 ft)",
            alt_up_tip: "Increase transition altitude (+100 ft, Shift+Click: +500 ft)",
            alt_input_tip: "Enter transition altitude in feet Above Ground Level (500 - 45000 ft)",
            slider_tip_tlod: "Drag handles to adjust Floor (ground) and Cruise (altitude) TLOD limits",
            slider_tip_olod: "Drag handles to adjust Floor (ground) and Cruise (altitude) OLOD limits",
            handle_floor_prefix: "Floor LOD: ",
            handle_cruise_prefix: "Cruise LOD: ",
            cloud_rec_title: "AUTO CLOUD RECOVERY",
            cloud_rec_tip: "Automatically reduces Volumetric Clouds by 1 tier if FPS drops critically, and restores or boosts when headroom allows",
            cloud_rec_toggle_tip: "Enable / disable Automatic Cloud Recovery protection",
            sec_perf: "PERFORMANCE MONITOR",
            sec_perf_tip: "Real-time frame rate, frame time, and 30-second stability trend",
            pacing_tip: "Frame pacing stability indicator (OPTIMAL, ACCEPTABLE, or STUTTER RISK)",
            pacing_optimal: "OPTIMAL",
            pacing_acceptable: "ACCEPTABLE",
            pacing_heavy: "STUTTER RISK",
            disp_fps_lbl: "DISPLAYED FPS",
            disp_fps_tip: "Final displayed frame rate (including DLSSG 2X/3X/4X MFG, FSR 3, or OFXR) vs native SimConnect base FPS",
            cpu_mt_lbl: "FRAME TIME",
            cpu_mt_tip: "Derived native frame time in ms (1000 / SimConnect Base FPS + GPU/CPU load heuristics - not internal DevMode hooks)",
            trend_title: "30S TREND",
            trend_tip: "30-second FPS stability sparkline and net FPS variation",
            standby: "STANDBY",
            gpu_tip: "Graphics card core utilization (%) and temperature (C)",
            cpu_tip: "Processor utilization (%) and package temperature (C)",
            vram_tip: "Dedicated Video RAM currently used vs total available (GB)",
            cache_lbl: "CACHE",
            cache_tip: "Active MSFS Rolling Cache size in gigabytes (GB)",
            start_mon: "START MONITORING",
            stop_mon: "STOP MONITORING",
            blackbox_tip: "Start / Stop Blackbox flight performance recording",
            locked: "LOCKED"
        }
    };

    function pt(key) {
        let dict = PANEL_I18N.en;
        return dict[key] || key;
    }

    function setElText(id, text) {
        let el = document.getElementById(id);
        if (el) el.textContent = text;
    }

    function setElTitle(id, titleText) {
        let el = document.getElementById(id);
        if (el) {
            el.setAttribute("data-scx-tip", sanitizeCoherentText(titleText));
            if (el.hasAttribute("title") && el.id !== "SceneryX_Remote") {
                el.removeAttribute("title");
            }
        }
    }

    // 100% CoherentGT-safe ASCII sanitizer & inline SVG vector icons (zero missing-glyph white boxes)
    function sanitizeCoherentText(str) {
        return String(str === undefined || str === null ? "" : str)
            .replace(/[\u279C\u2794\u2192]/g, " -> ")
            .replace(/[\u2014\u2013]/g, " - ")
            .replace(/[\u2022\u00B7]/g, " / ")
            .replace(/[\u2713\u2714]/g, "OK")
            .replace(/\u00B0/g, " deg ")
            .replace(/[\u25BE\u25B4\u25BC\u25B2]/g, "")
            .replace(/\s{2,}/g, " ")
            .trim();
    }

    function escapeHtmlSafe(str) {
        return String(str === undefined || str === null ? "" : str)
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;");
    }

    const SCX_SVG_ARROW_XS = '<span class="scx-inline-arrow"><svg viewBox="0 0 14 10" width="10" height="8" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><line x1="1" y1="5" x2="12" y2="5"></line><polyline points="8 1.5 12 5 8 8.5"></polyline></svg></span>';
    const SCX_SVG_ARROW_SM = '<span class="scx-inline-arrow"><svg viewBox="0 0 16 12" width="12" height="10" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><line x1="1" y1="6" x2="14" y2="6"></line><polyline points="9 2 14 6 9 10"></polyline></svg></span>';
    const SCX_SVG_ARROW_LG = '<span class="scx-inline-arrow"><svg viewBox="0 0 18 12" width="16" height="11" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><line x1="1" y1="6" x2="16" y2="6"></line><polyline points="11 2 16 6 11 10"></polyline></svg></span>';
    const SCX_SVG_CHECK_SM = '<span class="scx-inline-check"><svg viewBox="0 0 24 24" width="12" height="12" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"></polyline></svg></span>';

    function buildPanelSplitGradeHtml(gradeLtr, scorePct) {
        let g = String(gradeLtr || "B").trim().toUpperCase();
        if (!/^[SABCD]$/.test(g)) g = "B";
        let scHtml = (scorePct != null && isFinite(Number(scorePct)))
            ? ('<span class="scx-split-grade-pct">' + Math.round(Number(scorePct)) + '%</span>')
            : '';
        return '<span class="scx-split-grade is-grade-' + g.toLowerCase() + '">' +
            '<span class="scx-split-grade-ltr">' + escapeHtmlSafe(g) + '</span>' +
            scHtml +
            '</span>';
    }

    let isConnected = false;
    let fpsHistory = [];
    let wasRecording = false;
    let isSmartLodToggling = false;
    let isBlackboxToggling = false;
    let lastSmartLodToggleTime = 0;
    let currentIsExtAutoFps = false;

    // Dual LOD State
    let currentTlodFloor = 100;
    let currentTlodCruise = 200;
    let currentTlodAlt = 3000;
    let currentTlodLive = 100;

    let currentOlodFloor = 100;
    let currentOlodCruise = 200;
    let currentOlodAlt = 3000;
    let currentOlodLive = 100;

    let tlodIsManual = false;
    let olodIsManual = false;
    let currentIsVr = false;
    let currentLodActive = false;
    let currentCloudRecovery = false;
    let isCloudRecoveryToggling = false;
    let lastCloudRecoveryToggleTime = 0;

    let isSliderDragging = false;
    let isUserInteracting = false;
    let userInteractionTimeout = null;
    let debounceTimer = null;

    let tlodController = null;
    let olodController = null;

    function getApiBase() {
        return API_BASE;
    }

    function applyPanelLanguage() {
        currentLang = "en";

        setElText("offline-title-text", pt("offline_title"));
        setElText("offline-sub-text", pt("offline_sub"));
        setElTitle("live-gfx-mode-badge", "Active MSFS display mode (2D or VR)");
        setElTitle("live-gfx-preset-badge", "Active Scenery X graphics profile");
        setElTitle("smart-lod-live-readout", "Current live TLOD and OLOD active inside MSFS");

        setElText("lgfx-lbl-max_fps", pt("lbl_max_fps"));
        setElText("lgfx-lbl-clouds", pt("lbl_clouds"));
        setElText("lgfx-lbl-precaching", pt("lbl_precaching"));
        setElText("lgfx-lbl-terrain_shadows", pt("lbl_terrain_shadows"));
        setElText("lgfx-lbl-buildings", pt("lbl_buildings"));
        setElText("lgfx-lbl-trees", pt("lbl_trees"));
        setElText("lgfx-lbl-plants", pt("lbl_plants"));
        setElText("lgfx-lbl-grass", pt("lbl_grass"));

        setElTitle("lgfx-item-max_fps", pt("row_tip_max_fps"));
        setElTitle("lgfx-item-clouds", pt("row_tip_clouds"));
        setElTitle("lgfx-item-precaching", pt("row_tip_precaching"));
        setElTitle("lgfx-item-terrain_shadows", pt("row_tip_terrain_shadows"));
        setElTitle("lgfx-item-buildings", pt("row_tip_buildings"));
        setElTitle("lgfx-item-trees", pt("row_tip_trees"));
        setElTitle("lgfx-item-plants", pt("row_tip_plants"));
        setElTitle("lgfx-item-grass", pt("row_tip_grass"));

        setElTitle("lgfx-input-max_fps", pt("input_fps_tip"));
        setElTitle("lgfx-ddbtn-max_fps", pt("presets_fps_tip"));
        setElText("lgfx-opt-max_fps-off", pt("fps_off_opt"));

        let pinKeys = ["max_fps", "clouds", "precaching", "terrain_shadows", "buildings", "trees", "plants", "grass"];
        for (let i = 0; i < pinKeys.length; i++) {
            setElTitle("lgfx-pin-" + pinKeys[i], pt("pin_tip"));
            let menu = document.getElementById("lgfx-menu-" + pinKeys[i]);
            if (menu && pinKeys[i] !== "max_fps" && pinKeys[i] !== "terrain_shadows") {
                let opts = menu.getElementsByClassName("lgfx-dd-option");
                for (let j = 0; j < opts.length; j++) {
                    let dv = parseInt(opts[j].getAttribute("data-val"), 10);
                    if (dv === 0) opts[j].textContent = pt("q_low");
                    else if (dv === 1) opts[j].textContent = pt("q_med");
                    else if (dv === 2) opts[j].textContent = pt("q_high");
                    else if (dv === 3) opts[j].textContent = pt("q_ultra");
                }
            } else if (menu && pinKeys[i] === "terrain_shadows") {
                let opts = menu.getElementsByClassName("lgfx-dd-option");
                for (let j = 0; j < opts.length; j++) {
                    let dv = parseInt(opts[j].getAttribute("data-val"), 10);
                    if (dv === 0) opts[j].textContent = pt("q_off");
                }
            }
        }

        setElText("lgfx-pinned-label", pt("pinned_count_label"));
        setElTitle("lgfx-footer-hint", pt("pinned_count_tip"));
        setElTitle("lgfx-apply-btn", pt("apply_btn_tip"));

        setElTitle("smart-lod-toggle-btn", pt("toggle_smart_lod_tip"));
        setElText("smart-lod-autofps-lock-msg", pt("autofps_lock_msg"));
        setElTitle("smart-lod-autofps-lock-msg", pt("autofps_lock_tip"));

        setElTitle("tlod-title-group", pt("tlod_title_tip"));
        setElTitle("tlod-name-label", pt("tlod_title_tip"));
        setElTitle("tlod-mode-badge", pt("tlod_badge_tip"));
        setElTitle("olod-title-group", pt("olod_title_tip"));
        setElTitle("olod-name-label", pt("olod_title_tip"));
        setElTitle("olod-mode-badge", pt("olod_badge_tip"));

        setElText("tlod-floor-lbl", pt("floor_lbl"));
        setElText("tlod-cruise-lbl", pt("cruise_lbl"));
        setElText("tlod-alt-lbl", pt("alt_lbl"));
        setElText("olod-floor-lbl", pt("floor_lbl"));
        setElText("olod-cruise-lbl", pt("cruise_lbl"));
        setElText("olod-alt-lbl", pt("alt_lbl"));

        setElTitle("tlod-floor-param", pt("floor_tip_tlod"));
        setElTitle("tlod-cruise-param", pt("cruise_tip_tlod"));
        setElTitle("tlod-alt-param", pt("alt_tip_tlod"));
        setElTitle("olod-floor-param", pt("floor_tip_olod"));
        setElTitle("olod-cruise-param", pt("cruise_tip_olod"));
        setElTitle("olod-alt-param", pt("alt_tip_olod"));

        setElTitle("tlod-alt-down", pt("alt_down_tip"));
        setElTitle("tlod-alt-up", pt("alt_up_tip"));
        setElTitle("tlod-alt-input", pt("alt_input_tip"));
        setElTitle("olod-alt-down", pt("alt_down_tip"));
        setElTitle("olod-alt-up", pt("alt_up_tip"));
        setElTitle("olod-alt-input", pt("alt_input_tip"));

        setElTitle("tlod-dual-container", pt("slider_tip_tlod"));
        setElTitle("olod-dual-container", pt("slider_tip_olod"));

        setElText("cloud-recovery-title", pt("cloud_rec_title"));
        setElTitle("cloud-recovery-bar", pt("cloud_rec_tip"));
        setElTitle("cloud-recovery-toggle-btn", pt("cloud_rec_toggle_tip"));

        setElTitle("live-pacing-status", pt("pacing_tip"));

        setElText("lbl-displayed-fps", pt("disp_fps_lbl"));
        setElTitle("perf-metric-fps", pt("disp_fps_tip"));
        setElText("lbl-cpu-mt", pt("cpu_mt_lbl"));
        setElTitle("perf-metric-mt", pt("cpu_mt_tip"));

        setElText("lbl-sparkline-trend", pt("trend_title"));
        setElTitle("sparkline-box", pt("trend_tip"));

        setElTitle("metric-card-gpu", pt("gpu_tip"));
        setElTitle("metric-card-cpu", pt("cpu_tip"));
        setElTitle("metric-card-vram", pt("vram_tip"));
        setElText("lbl-metric-cache", pt("cache_lbl"));
        setElTitle("metric-card-cache", pt("cache_tip"));

        setElTitle("blackbox-toggle-btn", pt("blackbox_tip"));
        let lblRec = document.getElementById("rec-btn-label");
        if (lblRec) {
            lblRec.textContent = wasRecording ? pt("stop_mon") : pt("start_mon");
        }
    }

    function setConnectedState(online) {
        let changed = (isConnected !== online);
        isConnected = online;
        let discView = document.getElementById("disconnected-view");
        let connView = document.getElementById("connected-view");

        if (online) {
            if (discView) {
                discView.classList.add("hidden");
                discView.style.display = "none";
            }
            if (connView) {
                connView.classList.remove("hidden");
                connView.style.display = "flex";
            }
        } else {
            isSmartLodToggling = false;
            isBlackboxToggling = false;
            isPanelPauseModalOpen = false;
            let pMod = document.getElementById("scx-pause-modal");
            if (pMod) pMod.className = "scx-pause-modal hidden";
            if (typeof window.sceneryxHideAllPopovers === "function") {
                window.sceneryxHideAllPopovers();
            }
            if (discView) {
                discView.classList.remove("hidden");
                discView.style.display = "flex";
            }
            if (connView) {
                connView.classList.add("hidden");
                connView.style.display = "none";
            }
        }
        if (changed) {
            notifyHeight(true);
            if (!online) {
                scheduleMsfsHeightFit("offlineState");
            }
        }
    }

    function setAxisUiState(axis, isManual, isOff) {
        let badge = document.getElementById(axis + "-mode-badge");
        let txt = document.getElementById(axis + "-badge-text");
        let card = document.getElementById(axis + "-card");
        if (axis === "tlod") tlodIsManual = isManual;
        else olodIsManual = isManual;

        if (txt && badge) {
            if (currentIsExtAutoFps) {
                badge.className = "badge-tag badge-off";
                txt.textContent = "AUTOFPS";
                if (card) {
                    card.classList.remove("auto-locked");
                    card.classList.remove("mode-auto");
                    card.classList.add("mode-man");
                }
            } else if (!currentLodActive || isManual || isOff) {
                badge.className = "badge-tag badge-man";
                txt.textContent = "MAN";
                if (card) {
                    card.classList.remove("auto-locked");
                    card.classList.remove("mode-auto");
                    card.classList.add("mode-man");
                }
            } else {
                badge.className = "badge-tag badge-auto";
                txt.textContent = "AUTO";
                if (card) {
                    card.classList.add("auto-locked");
                    card.classList.add("mode-auto");
                    card.classList.remove("mode-man");
                }
            }
        }
    }

    // Pure DIV Dual Slider Controller (Snapping 5 by 5, no dots, 100% centered)
    class DualSliderController {
        constructor(axis, maxVal, getValues, setValues, onCommit) {
            this.axis = axis;
            this.maxVal = maxVal;
            this.minVal = 10;
            this.step = 5;
            this.getValues = getValues;
            this.setValues = setValues;
            this.onCommit = onCommit;

            this.container = document.getElementById(axis + "-dual-container");
            this.highlight = document.getElementById(axis + "-track-highlight");
            this.floorHandle = document.getElementById(axis + "-floor-handle");
            this.cruiseHandle = document.getElementById(axis + "-cruise-handle");
            this.floorValEl = document.getElementById(axis + "-floor-val");
            this.cruiseValEl = document.getElementById(axis + "-cruise-val");

            this.activeHandle = null;
            this.isDragging = false;

            this.initEvents();
        }

        updateUI(floor, cruise) {
            if (!this.container) return;
            floor = Math.max(0, Math.min(this.maxVal, Math.round(Number(floor) || 0)));
            cruise = Math.max(0, Math.min(this.maxVal, Math.round(Number(cruise) || 0)));

            let floorPct = (floor / this.maxVal) * 100;
            let cruisePct = (cruise / this.maxVal) * 100;

            if (this.floorHandle) {
                this.floorHandle.style.left = floorPct + "%";
                this.floorHandle.setAttribute("data-scx-tip", pt("handle_floor_prefix") + floor);
                this.floorHandle.removeAttribute("title");
            }
            if (this.cruiseHandle) {
                this.cruiseHandle.style.left = cruisePct + "%";
                this.cruiseHandle.setAttribute("data-scx-tip", pt("handle_cruise_prefix") + cruise);
                this.cruiseHandle.removeAttribute("title");
            }
            if (this.highlight) {
                let leftPct = Math.min(floorPct, cruisePct);
                let widthPct = Math.abs(cruisePct - floorPct);
                this.highlight.style.left = leftPct + "%";
                this.highlight.style.width = widthPct + "%";
            }
            if (this.floorValEl) this.floorValEl.textContent = floor;
            if (this.cruiseValEl) this.cruiseValEl.textContent = cruise;
        }

        calcValFromClientX(clientX) {
            if (!this.container) return 0;
            let rect = this.container.getBoundingClientRect();
            if (rect.width <= 0) return 0;
            let x = clientX - rect.left;
            let pct = Math.max(0, Math.min(1, x / rect.width));
            let rawVal = pct * this.maxVal;
            let snappedVal = Math.round(rawVal / this.step) * this.step;
            return Math.max(this.minVal, Math.min(this.maxVal, snappedVal));
        }

        initEvents() {
            if (!this.container) return;
            let self = this;

            function startDrag(handleType, e) {
                if (currentIsExtAutoFps) return;
                if (currentLodActive) {
                    disengageSmartLodFromManualAction(true);
                }
                e.preventDefault();
                e.stopPropagation();
                self.activeHandle = handleType;
                self.isDragging = true;
                self.hasMovedDuringDrag = false;
                isSliderDragging = true;
                markUserInteracting();

                if (handleType === 'floor') {
                    if (self.floorHandle) self.floorHandle.classList.add("active");
                } else {
                    if (self.cruiseHandle) self.cruiseHandle.classList.add("active");
                }
            }

            if (this.floorHandle) {
                this.floorHandle.addEventListener("mousedown", function (e) { startDrag("floor", e); });
                this.floorHandle.addEventListener("touchstart", function (e) { startDrag("floor", e); }, { passive: false });
            }

            if (this.cruiseHandle) {
                this.cruiseHandle.addEventListener("mousedown", function (e) { startDrag("cruise", e); });
                this.cruiseHandle.addEventListener("touchstart", function (e) { startDrag("cruise", e); }, { passive: false });
            }

            // Click / mousedown on track jumps closest handle
            this.container.addEventListener("mousedown", function (e) {
                if (currentIsExtAutoFps) return;
                if (e.target === self.floorHandle || e.target === self.cruiseHandle) return;
                if (currentLodActive) {
                    disengageSmartLodFromManualAction(true);
                }
                e.preventDefault();
                let clickedVal = self.calcValFromClientX(e.clientX);
                let current = self.getValues();
                let distFloor = Math.abs(clickedVal - current.floor);
                let distCruise = Math.abs(clickedVal - current.cruise);

                let chosenHandle = (distFloor <= distCruise) ? "floor" : "cruise";
                self.activeHandle = chosenHandle;
                self.isDragging = true;
                self.hasMovedDuringDrag = true;
                isSliderDragging = true;
                markUserInteracting();

                if (chosenHandle === "floor") {
                    if (self.floorHandle) self.floorHandle.classList.add("active");
                    let newFloor = Math.min(clickedVal, current.cruise);
                    self.setValues(newFloor, current.cruise);
                    self.updateUI(newFloor, current.cruise);
                    self.onCommit(newFloor);
                } else {
                    if (self.cruiseHandle) self.cruiseHandle.classList.add("active");
                    let newCruise = Math.max(clickedVal, current.floor);
                    self.setValues(current.floor, newCruise);
                    self.updateUI(current.floor, newCruise);
                    self.onCommit(newCruise);
                }
            });

            // Global mouse move & mouse up
            window.addEventListener("mousemove", function (e) {
                if (!self.isDragging || !self.activeHandle) return;
                e.preventDefault();
                self.hasMovedDuringDrag = true;
                markUserInteracting();
                let val = self.calcValFromClientX(e.clientX);
                let current = self.getValues();

                if (self.activeHandle === "floor") {
                    let newFloor = Math.min(val, current.cruise);
                    self.setValues(newFloor, current.cruise);
                    self.updateUI(newFloor, current.cruise);
                    self.onCommit(newFloor);
                } else if (self.activeHandle === "cruise") {
                    let newCruise = Math.max(val, current.floor);
                    self.setValues(current.floor, newCruise);
                    self.updateUI(current.floor, newCruise);
                    self.onCommit(newCruise);
                }
            });

            window.addEventListener("touchmove", function (e) {
                if (!self.isDragging || !self.activeHandle || !e.touches || e.touches.length === 0) return;
                e.preventDefault();
                self.hasMovedDuringDrag = true;
                markUserInteracting();
                let touch = e.touches[0];
                let val = self.calcValFromClientX(touch.clientX);
                let current = self.getValues();

                if (self.activeHandle === "floor") {
                    let newFloor = Math.min(val, current.cruise);
                    self.setValues(newFloor, current.cruise);
                    self.updateUI(newFloor, current.cruise);
                    self.onCommit(newFloor);
                } else if (self.activeHandle === "cruise") {
                    let newCruise = Math.max(val, current.floor);
                    self.setValues(current.floor, newCruise);
                    self.updateUI(current.floor, newCruise);
                    self.onCommit(newCruise);
                }
            }, { passive: false });

            function stopDrag() {
                if (self.isDragging) {
                    let lastHandle = self.activeHandle;
                    let moved = self.hasMovedDuringDrag;
                    self.isDragging = false;
                    self.hasMovedDuringDrag = false;
                    isSliderDragging = false;
                    if (self.floorHandle) self.floorHandle.classList.remove("active");
                    if (self.cruiseHandle) self.cruiseHandle.classList.remove("active");
                    self.activeHandle = null;
                    markUserInteracting();
                    let current = self.getValues();
                    let finalVal = (lastHandle === "cruise") ? current.cruise : current.floor;
                    if (!moved) {
                        self.onCommit(finalVal);
                    } else {
                        sendAxisConfigUpdate(self.axis, finalVal);
                    }
                }
            }

            window.addEventListener("mouseup", stopDrag);
            window.addEventListener("touchend", stopDrag);
            window.addEventListener("touchcancel", stopDrag);
        }
    }

    function disengageSmartLodFromManualAction(skipNetwork) {
        if (!currentLodActive || currentIsExtAutoFps) return;
        currentLodActive = false;
        isSmartLodToggling = true;
        lastSmartLodToggleTime = Date.now();
        markUserInteracting();
        let btnLod = document.getElementById("smart-lod-toggle-btn");
        let lblLod = document.getElementById("smart-lod-btn-label");
        if (btnLod) {
            btnLod.className = "switch-btn switch-off";
            btnLod.setAttribute("aria-checked", "false");
        }
        if (lblLod) lblLod.textContent = "OFF";
        setAxisUiState("tlod", true, false);
        setAxisUiState("olod", true, false);
        updateEfbTabStatusDots({ lodActive: false });

        setTimeout(function () {
            isSmartLodToggling = false;
        }, 2500);

        if (skipNetwork) return;

        try {
            let xhr = new XMLHttpRequest();
            xhr.open("POST", getApiBase() + "/smart_lod/set_lod", true);
            xhr.setRequestHeader("Content-Type", "application/json");
            xhr.timeout = 2500;
            xhr.onload = xhr.onerror = xhr.ontimeout = function () {
                isSmartLodToggling = false;
            };
            xhr.send(JSON.stringify({
                disengage_auto: true,
                mode: currentIsVr ? "VR" : "2D",
                axis: "tlod",
                tlod: currentTlodFloor,
                base: currentTlodFloor,
                target: currentTlodCruise,
                altitude: currentTlodAlt
            }));
        } catch (e) {
            isSmartLodToggling = false;
        }
    }

    function markUserInteracting() {
        isUserInteracting = true;
        if (userInteractionTimeout) clearTimeout(userInteractionTimeout);
        userInteractionTimeout = setTimeout(function () {
            isUserInteracting = false;
        }, 2500);
    }

    let lastAxisSendTime = { tlod: 0, olod: 0 };
    let axisThrottleTimers = { tlod: null, olod: null };

    function queueAxisConfigUpdate(axis, directVal) {
        markUserInteracting();
        let now = Date.now();
        let elapsed = now - (lastAxisSendTime[axis] || 0);
        if (axisThrottleTimers[axis]) {
            clearTimeout(axisThrottleTimers[axis]);
            axisThrottleTimers[axis] = null;
        }
        if (elapsed >= 80) {
            lastAxisSendTime[axis] = now;
            sendAxisConfigUpdate(axis, directVal);
        } else {
            axisThrottleTimers[axis] = setTimeout(function () {
                lastAxisSendTime[axis] = Date.now();
                axisThrottleTimers[axis] = null;
                sendAxisConfigUpdate(axis, directVal);
            }, 80 - elapsed);
        }
    }

    function sendAxisConfigUpdate(axis, directVal) {
        let mode = currentIsVr ? "VR" : "2D";
        let baseVal = (axis === "tlod") ? currentTlodFloor : currentOlodFloor;
        let targetVal = (axis === "tlod") ? currentTlodCruise : currentOlodCruise;
        let altVal = (axis === "tlod") ? currentTlodAlt : currentOlodAlt;

        if (!currentLodActive) {
            let valToWrite = (directVal !== undefined) ? directVal : baseVal;
            let payload = {
                disengage_auto: true,
                mode: mode,
                axis: axis,
                base: baseVal,
                target: targetVal,
                altitude: altVal
            };
            payload[axis] = valToWrite;
            let urlLod = getApiBase() + "/smart_lod/set_lod";
            let xhrLod = new XMLHttpRequest();
            xhrLod.open("POST", urlLod, true);
            xhrLod.setRequestHeader("Content-Type", "application/json");
            xhrLod.timeout = 2500;
            xhrLod.send(JSON.stringify(payload));
        } else {
            let urlCfg = getApiBase() + "/smart_lod/axis_config";
            let xhrCfg = new XMLHttpRequest();
            xhrCfg.open("POST", urlCfg, true);
            xhrCfg.setRequestHeader("Content-Type", "application/json");
            xhrCfg.timeout = 2500;
            xhrCfg.send(JSON.stringify({
                mode: mode,
                axis: axis,
                base: baseVal,
                target: targetVal,
                altitude: altVal
            }));
        }
    }

    function resetToProfile(axis) {
        if (!axis) axis = "all";
        setAxisUiState("tlod", true, false);
        setAxisUiState("olod", true, false);
        isUserInteracting = false;

        let url = getApiBase() + "/smart_lod/reset_to_profile?axis=" + axis + "&_=" + Date.now();
        let xhr = new XMLHttpRequest();
        xhr.open("GET", url, true);
        xhr.timeout = 2000;
        xhr.onload = function () {
            if (xhr.status >= 200 && xhr.status < 300) {
                try {
                    let res = JSON.parse(xhr.responseText);
                    if (res && res.current_tlod !== undefined) {
                        let t = res.current_tlod;
                        let o = res.current_olod;
                        let tCruise = Math.min(400, t + 50);
                        let oCruise = Math.min(300, o + 50);
                        currentTlodFloor = t;
                        currentTlodCruise = tCruise;
                        currentOlodFloor = o;
                        currentOlodCruise = oCruise;
                        if (tlodController) tlodController.updateUI(t, tCruise);
                        if (olodController) olodController.updateUI(o, oCruise);
                    }
                } catch (e) {}
            }
            pollTelemetry();
        };
        xhr.onerror = function () {
            pollTelemetry();
        };
        xhr.send();
    }

    // =========================================================
    // LIVE GRAPHICS ACCORDION & 5-PIN HEADER SYSTEM
    // =========================================================
    const LIVE_GFX_KEYS = ["max_fps", "clouds", "precaching", "terrain_shadows", "buildings", "trees", "plants", "grass"];

    function getQualityLabel(v) {
        let num = Number(v);
        if (num === 0) return pt("q_low");
        if (num === 1) return pt("q_med");
        if (num === 2) return pt("q_high");
        if (num === 3) return pt("q_ultra");
        return pt("q_high");
    }

    let liveGfxValues = {
        max_fps: 0,
        clouds: 2,
        precaching: 2,
        terrain_shadows: 512,
        buildings: 2,
        trees: 2,
        plants: 2,
        grass: 2
    };
    let profileGfxValues = {
        max_fps: 0,
        clouds: 2,
        precaching: 2,
        terrain_shadows: 512,
        buildings: 2,
        trees: 2,
        plants: 2,
        grass: 2
    };
    let stagedGfxValues = {};
    let pinnedGfxKeys = ["max_fps", "clouds", "precaching", "buildings", "trees"];
    let lastPinSaveTime = 0;
    let lastLiveGfxApplyTime = 0;
    let lastInCloudRed = false;
    let lastInCloudBoost = false;
    let lastRenderedPillsHtml = "";

    function formatPinnedPillText(key, val) {
        let v = (val !== undefined && val !== null) ? Number(val) : 0;
        switch (key) {
            case "max_fps":
                return pt("pill_max_fps") + " : " + (v > 0 ? v : "OFF");
            case "clouds":
                return pt("pill_clouds") + " : " + getQualityLabel(v);
            case "precaching":
                return pt("pill_precaching") + " : " + getQualityLabel(v);
            case "terrain_shadows":
                return pt("pill_terrain_shadows") + " : " + (v <= 0 ? pt("q_off") : v);
            case "buildings":
                return pt("pill_buildings") + " : " + getQualityLabel(v);
            case "trees":
                return pt("pill_trees") + " : " + getQualityLabel(v);
            case "plants":
                return pt("pill_plants") + " : " + getQualityLabel(v);
            case "grass":
                return pt("pill_grass") + " : " + getQualityLabel(v);
            default:
                return key + " : " + v;
        }
    }

    function renderPinnedPills(inCloudRed, inCloudBoost) {
        if (inCloudRed !== undefined) lastInCloudRed = !!inCloudRed;
        if (inCloudBoost !== undefined) lastInCloudBoost = !!inCloudBoost;

        let container = document.getElementById("pinned-pills-container");
        if (container) {
            let html = "";
            let keysToShow = (pinnedGfxKeys && pinnedGfxKeys.length > 0) ? pinnedGfxKeys.slice(0, 5) : ["max_fps", "clouds", "precaching", "buildings", "trees"];
            for (let i = 0; i < keysToShow.length; i++) {
                let k = keysToShow[i];
                let v = liveGfxValues[k];
                let txt = formatPinnedPillText(k, v);
                let tip = pt("row_tip_" + k) || txt;
                let styleAttr = "";
                if (k === "clouds") {
                    if (lastInCloudRed) styleAttr = ' style="color: #fbbf24;"';
                    else if (lastInCloudBoost) styleAttr = ' style="color: #10b981;"';
                }
                html += '<span class="hl-tag" data-pin-key="' + k + '" data-scx-tip="' + tip.replace(/"/g, '&quot;') + '"' + styleAttr + '>' + txt + '</span>';
            }
            if (html !== lastRenderedPillsHtml) {
                lastRenderedPillsHtml = html;
                container.innerHTML = html;
            }
        }

        // Sync pin button active states & counter
        for (let j = 0; j < LIVE_GFX_KEYS.length; j++) {
            let gk = LIVE_GFX_KEYS[j];
            let btn = document.getElementById("lgfx-pin-" + gk);
            if (btn) {
                if (pinnedGfxKeys.indexOf(gk) !== -1) {
                    btn.className = "lgfx-pin-btn pinned";
                } else {
                    btn.className = "lgfx-pin-btn";
                }
            }
        }
        let elCount = document.getElementById("lgfx-pin-count");
        if (elCount) {
            elCount.textContent = String(pinnedGfxKeys.length);
        }
    }

    let openDropdownKey = null;

    function formatLiveGfxDisplayVal(key, val) {
        let v = (val !== undefined && val !== null) ? Number(val) : 0;
        if (key === "max_fps") {
            return v > 0 ? String(v) : "OFF";
        }
        if (key === "terrain_shadows") {
            return v <= 0 ? pt("q_off") : String(v);
        }
        return getQualityLabel(v);
    }

    function closeAllLiveGfxDropdowns() {
        openDropdownKey = null;
        for (let i = 0; i < LIVE_GFX_KEYS.length; i++) {
            let k = LIVE_GFX_KEYS[i];
            let menu = document.getElementById("lgfx-menu-" + k);
            if (menu) menu.className = "lgfx-dropdown-menu hidden";
            let btn = document.getElementById("lgfx-ddbtn-" + k);
            if (btn && k !== "max_fps") {
                btn.className = stagedGfxValues.hasOwnProperty(k) ? "lgfx-dd-trigger dirty" : "lgfx-dd-trigger";
            }
        }
    }

    document.addEventListener("click", function () {
        if (openDropdownKey !== null) {
            closeAllLiveGfxDropdowns();
        }
    });

    function syncLiveGfxSelectsFromTelemetry() {
        let hasDirty = false;
        for (let i = 0; i < LIVE_GFX_KEYS.length; i++) {
            let k = LIVE_GFX_KEYS[i];
            let effectiveVal = stagedGfxValues.hasOwnProperty(k) ? stagedGfxValues[k] : liveGfxValues[k];
            let isDirty = stagedGfxValues.hasOwnProperty(k);
            if (isDirty) hasDirty = true;

            if (k === "max_fps") {
                let inp = document.getElementById("lgfx-input-max_fps");
                let wrap = document.getElementById("lgfx-ctrl-max_fps");
                let isOffVal = (Number(effectiveVal) <= 0);
                if (inp && document.activeElement !== inp) {
                    inp.value = isOffVal ? "OFF" : String(effectiveVal);
                }
                if (wrap) {
                    let isEditingNumeric = (inp && document.activeElement === inp);
                    let wCls = "lgfx-combo-wrap";
                    if (isDirty) wCls += " dirty";
                    if (isOffVal && !isEditingNumeric) wCls += " is-off";
                    wrap.className = wCls;
                }
            } else {
                let valSpan = document.getElementById("lgfx-val-" + k);
                if (valSpan) {
                    valSpan.textContent = formatLiveGfxDisplayVal(k, effectiveVal);
                }
                let btn = document.getElementById("lgfx-ddbtn-" + k);
                if (btn) {
                    let cls = "lgfx-dd-trigger";
                    if (openDropdownKey === k) cls += " open";
                    if (isDirty) cls += " dirty";
                    btn.className = cls;
                }
            }

            // Highlight selected option in dropdown menu
            let menu = document.getElementById("lgfx-menu-" + k);
            if (menu) {
                let opts = menu.getElementsByClassName("lgfx-dd-option");
                for (let oi = 0; oi < opts.length; oi++) {
                    let ov = parseInt(opts[oi].getAttribute("data-val"), 10);
                    if (ov === Number(effectiveVal)) {
                        opts[oi].className = "lgfx-dd-option selected";
                    } else {
                        opts[oi].className = "lgfx-dd-option";
                    }
                }
            }

            // Update per-item Reset to Active Profile button state & tooltip
            let resetBtn = document.getElementById("lgfx-reset-" + k);
            if (resetBtn) {
                let profVal = profileGfxValues[k];
                let isModifiedFromProfile = (profVal !== undefined && Number(effectiveVal) !== Number(profVal));
                resetBtn.className = isModifiedFromProfile ? "lgfx-reset-btn modified" : "lgfx-reset-btn";
                resetBtn.setAttribute("data-scx-tip", pt("reset_profile_prefix") + " (" + formatLiveGfxDisplayVal(k, profVal) + ")");
                resetBtn.removeAttribute("title");
            }
        }

        let applyBtn = document.getElementById("lgfx-apply-btn");
        if (applyBtn && applyBtn.className.indexOf("btn-applied") === -1) {
            if (hasDirty) {
                applyBtn.className = "lgfx-apply-btn btn-dirty";
                applyBtn.textContent = pt("apply_dirty_btn");
            } else {
                applyBtn.className = "lgfx-apply-btn";
                applyBtn.textContent = pt("apply_btn");
            }
        }
    }

    // =========================================================
    // FULL-VIEW 4-TAB EFB NAVIGATION CONTROLLER (PERSISTENT V1)
    // Tabs: flight (default) | graphics | lod | perf
    // =========================================================
    const SCX_EFB_TABS = ["flight", "graphics", "lod", "perf"];
    const SCX_TAB_STORAGE_KEY = "scx_panel_active_tab_v1";
    let activeEfbTab = "flight";
    let lastFlightDotActive = false;
    let lastLodDotActive = false;
    let lastPerfDotState = ""; // "", "emerald", "amber", "red"
    let lastPerfSnapshot = null;

    function normalizeEfbTab(tabId) {
        let s = String(tabId || "").toLowerCase().trim();
        return SCX_EFB_TABS.indexOf(s) !== -1 ? s : "flight";
    }

    function loadActiveEfbTabFromStorage() {
        let loaded = null;
        try {
            if (typeof window !== "undefined" && window.localStorage) {
                loaded = window.localStorage.getItem(SCX_TAB_STORAGE_KEY);
            }
        } catch (e) {}
        if (!loaded) {
            try {
                if (typeof GetStoredData === "function") {
                    loaded = GetStoredData(SCX_TAB_STORAGE_KEY);
                }
            } catch (e) {}
        }
        activeEfbTab = normalizeEfbTab(loaded || "flight");
        return activeEfbTab;
    }

    function persistActiveEfbTab(tabId) {
        let norm = normalizeEfbTab(tabId);
        try {
            if (typeof window !== "undefined" && window.localStorage) {
                window.localStorage.setItem(SCX_TAB_STORAGE_KEY, norm);
            }
        } catch (e) {}
        try {
            if (typeof SetStoredData === "function") {
                SetStoredData(SCX_TAB_STORAGE_KEY, norm);
            }
        } catch (e) {}
    }

    // =========================================================
    // TEXT SIZE: fixed per display. In VR the whole panel is drawn at 150% by
    // SceneryX_Remote.size150.css (made by tools/build_panel_text_sizes.py); 2D stays at 100%.
    // =========================================================
    const SCX_TEXT_SIZES = [100, 150];
    const SCX_TEXT_SIZE_BY_MODE = { vr: 150, desk: 100 };
    let scxTextSize = 100;
    let scxTextSizeMode = "";

    function textSizeModeKey() {
        return currentIsVr ? "vr" : "desk";
    }

    function applyTextSize(size, opts) {
        opts = opts || {};
        let s = SCX_TEXT_SIZES.indexOf(size) !== -1 ? size : 100;
        let changed = (s !== scxTextSize);
        scxTextSize = s;
        let link = document.getElementById("scx-text-size-css");
        if (s === 100) {
            if (link && link.parentNode) link.parentNode.removeChild(link);
        } else {
            if (!link) {
                link = document.createElement("link");
                link.id = "scx-text-size-css";
                link.rel = "stylesheet";
                document.head.appendChild(link);
            }
            let href = "SceneryX_Remote.size" + s + ".css";
            if (link.getAttribute("href") !== href) link.setAttribute("href", href);
        }
        if (changed && !opts.skipFit) {
            setTimeout(function () {
                try { scheduleMsfsHeightFit("text-size"); } catch (e) {}
                try { notifyHeight(true); } catch (e) {}
            }, 80);
        }
    }

    function syncTextSizeWithMode() {
        let modeKey = textSizeModeKey();
        if (modeKey === scxTextSizeMode) return;
        scxTextSizeMode = modeKey;
        applyTextSize(SCX_TEXT_SIZE_BY_MODE[modeKey]);
    }

    function updateEfbTabStatusDots(opts) {
        if (opts && opts.flightActive !== undefined) {
            lastFlightDotActive = !!opts.flightActive;
        }
        if (opts && opts.lodActive !== undefined) {
            lastLodDotActive = !!opts.lodActive;
        }
        if (opts && opts.perfState !== undefined) {
            lastPerfDotState = String(opts.perfState || "");
        }

        let dotFlight = document.getElementById("scx-tab-dot-flight");
        if (dotFlight) {
            let nextF = lastFlightDotActive ? "scx-tab-dot is-emerald" : "scx-tab-dot hidden";
            if (dotFlight.className !== nextF) dotFlight.className = nextF;
        }
        let dotLod = document.getElementById("scx-tab-dot-lod");
        if (dotLod) {
            let nextL = lastLodDotActive ? "scx-tab-dot is-emerald" : "scx-tab-dot hidden";
            if (dotLod.className !== nextL) dotLod.className = nextL;
        }
        let dotPerf = document.getElementById("scx-tab-dot-perf");
        if (dotPerf) {
            let nextP = "scx-tab-dot hidden";
            if (lastPerfDotState === "emerald") nextP = "scx-tab-dot is-emerald";
            else if (lastPerfDotState === "amber") nextP = "scx-tab-dot is-amber";
            else if (lastPerfDotState === "red") nextP = "scx-tab-dot is-red";
            if (dotPerf.className !== nextP) dotPerf.className = nextP;
        }
    }

    function renderPerfTelemetryDOM(snap) {
        if (!snap) return;
        let perf = snap.perf || {};
        let data = snap.data || {};
        let dispFps = snap.dispFps;
        let baseFps = snap.baseFps;
        let mtMs = snap.mtMs;
        let pacing = snap.pacing;
        let isRec = snap.isRec;

        let elFps = document.getElementById("live-fps-val");
        if (elFps) elFps.textContent = (dispFps && dispFps > 0) ? Math.round(dispFps) : "--";

        let elDispLbl = document.getElementById("lbl-displayed-fps");
        if (elDispLbl) {
            let fgMult = Number(perf.fg_multiplier || 1);
            if (fgMult >= 2 && dispFps && dispFps > 0) {
                elDispLbl.textContent = pt("disp_fps_lbl") + " (" + fgMult + "X)";
            } else {
                elDispLbl.textContent = pt("disp_fps_lbl");
            }
        }

        let elBase = document.getElementById("live-fps-base");
        if (elBase) elBase.textContent = (baseFps && baseFps > 0) ? Math.round(baseFps) : "--";

        let elMt = document.getElementById("live-mt-val");
        if (elMt) elMt.textContent = (mtMs && mtMs > 0) ? Number(mtMs).toFixed(1) : "--";

        let elPacingBadge = document.getElementById("live-pacing-status");
        if (elPacingBadge) {
            if (pacing === "OPTIMAL" || pacing === "FLUIDE") {
                elPacingBadge.className = "badge-tag badge-optimal";
                elPacingBadge.textContent = pt("pacing_optimal");
            } else if (pacing === "ACCEPTABLE" || pacing === "CHARGE" || pacing === "CHARG\u00C9") {
                elPacingBadge.className = "badge-tag badge-acceptable";
                elPacingBadge.textContent = pt("pacing_acceptable");
            } else {
                elPacingBadge.className = "badge-tag badge-heavy";
                elPacingBadge.textContent = pt("pacing_heavy");
            }
        }

        let btnRec = document.getElementById("blackbox-toggle-btn");
        let lblRec = document.getElementById("rec-btn-label");
        if (btnRec && !isBlackboxToggling) {
            if (isRec) {
                btnRec.className = "msfs-btn btn-rec-stop";
                if (lblRec) lblRec.textContent = pt("stop_mon");
            } else {
                btnRec.className = "msfs-btn btn-rec-start";
                if (lblRec) lblRec.textContent = pt("start_mon");
            }
        }

        drawSparkline();

        let elGpu = document.getElementById("live-gpu-val");
        if (elGpu) {
            let gpuPct = (data.gpu_util_pct !== undefined && data.gpu_util_pct !== null) ? data.gpu_util_pct : 0;
            elGpu.textContent = Math.round(Number(gpuPct) || 0);
        }
        let elGpuTemp = document.getElementById("live-gpu-temp");
        if (elGpuTemp) {
            let gpuTemp = (data.gpu_temp_c !== undefined && data.gpu_temp_c !== null) ? data.gpu_temp_c : (data.gpu_temp !== undefined ? data.gpu_temp : "--");
            let numGpu = Number(gpuTemp);
            elGpuTemp.textContent = (gpuTemp !== "--" && !isNaN(numGpu) && numGpu > 0) ? Math.round(numGpu) : "--";
        }

        let elCpu = document.getElementById("live-cpu-val");
        if (elCpu) {
            let cpuPct = (data.cpu_pct !== undefined && data.cpu_pct !== null) ? data.cpu_pct : 0;
            elCpu.textContent = Math.round(Number(cpuPct) || 0);
        }
        let elCpuTemp = document.getElementById("live-cpu-temp");
        if (elCpuTemp) {
            let cpuTemp = (data.cpu_temp_c !== undefined && data.cpu_temp_c !== null) ? data.cpu_temp_c : (data.cpu_temp !== undefined ? data.cpu_temp : "--");
            let numCpu = Number(cpuTemp);
            elCpuTemp.textContent = (cpuTemp !== "--" && !isNaN(numCpu) && numCpu > 0) ? Math.round(numCpu) : "--";
        }

        let elVram = document.getElementById("live-vram-val");
        if (elVram) {
            let vramUsed = data.vram_used_gb !== undefined ? data.vram_used_gb : "--";
            let vramTot = data.vram_total_gb !== undefined ? data.vram_total_gb : "--";
            if (vramUsed !== "--" && vramTot !== "--") {
                let vramTotClean = (typeof vramTot === "number" && vramTot % 1 === 0) ? vramTot.toFixed(0) : vramTot;
                elVram.textContent = vramUsed + " / " + vramTotClean;
            } else {
                elVram.textContent = "--";
            }
        }

        let elCache = document.getElementById("live-cache-val");
        if (elCache) {
            let cacheVal = data.rolling_cache_gb !== undefined ? data.rolling_cache_gb : 0.0;
            elCache.textContent = Number(cacheVal).toFixed(1);
        }
    }

    function setActiveEfbTab(tabId, opts) {
        let norm = normalizeEfbTab(tabId);
        let options = opts || {};
        closeAllLiveGfxDropdowns();
        activeEfbTab = norm;

        for (let i = 0; i < SCX_EFB_TABS.length; i++) {
            let tid = SCX_EFB_TABS[i];
            let isAct = (tid === norm);
            let tabBtn = document.getElementById("scx-tab-" + tid);
            if (tabBtn) {
                tabBtn.className = isAct ? "scx-efb-tab is-active" : "scx-efb-tab";
                tabBtn.setAttribute("aria-selected", isAct ? "true" : "false");
            }
            let paneEl = document.getElementById("tab-pane-" + tid);
            if (paneEl) {
                paneEl.className = isAct ? "scx-tab-pane is-active" : "scx-tab-pane";
            }
        }

        if (norm === "graphics") {
            syncLiveGfxSelectsFromTelemetry();
        } else if (norm === "perf") {
            if (lastPerfSnapshot) {
                renderPerfTelemetryDOM(lastPerfSnapshot);
            } else {
                drawSparkline();
            }
        }

        if (!options.skipPersist) {
            persistActiveEfbTab(norm);
        }
        if (!options.skipNotify) {
            notifyHeight(true);
        }
        if (!options.skipFit) {
            scheduleMsfsHeightFit("tab:" + norm);
        }
    }

    window.onSelectEfbTab = function (tabId, e) {
        if (e && e.stopPropagation) e.stopPropagation();
        if (e && e.preventDefault) e.preventDefault();
        if (typeof window.sceneryxHideAllPopovers === "function") {
            window.sceneryxHideAllPopovers();
        }
        setActiveEfbTab(tabId);
    };
    window.sceneryxGetActiveTab = function () {
        return activeEfbTab;
    };

    // =========================================================
    // NATIVE COHERENTGT GSX PRO L:VARS READER -> /api/gsx/state
    // =========================================================
    let lastGsxPushSig = "";
    let lastGsxPushTs = 0;

    function isCoherentSimVarReady() {
        try {
            if (!window.__scxPanelActive) return false;
            if (typeof SimVar === "undefined" || typeof SimVar.GetSimVarValue !== "function") return false;
            if (typeof SimVar.IsReady === "function" && !SimVar.IsReady()) return false;
            return true;
        } catch (e) {
            return false;
        }
    }

    function readSimVarNumSafe(name) {
        if (!isCoherentSimVarReady()) return null;
        try {
            let v = SimVar.GetSimVarValue(name, "number");
            return (typeof v === "number" && !isNaN(v)) ? Math.round(v) : 0;
        } catch (e) {}
        return null;
    }

    function pollAndPushGsxLvars() {
        if (!isCoherentSimVarReady()) {
            return;
        }
        let deboardSt = readSimVarNumSafe("L:FSDT_GSX_DEBOARDING_STATE");
        if (deboardSt === null) return;
        let boardSt = readSimVarNumSafe("L:FSDT_GSX_BOARDING_STATE") || 0;
        let paxDeb = readSimVarNumSafe("L:FSDT_GSX_NUMPASSENGERS_DEBOARDING") || 0;
        let paxDebTot = readSimVarNumSafe("L:FSDT_GSX_NUMPASSENGERS_DEBOARDING_TOTAL") || 0;
        let coupled = (readSimVarNumSafe("L:FSDT_GSX_COUPLED") || 0) > 0;
        let jetway = readSimVarNumSafe("L:FSDT_GSX_JETWAY") || 0;

        let onGroundNow = true;
        try {
            let og = SimVar.GetSimVarValue("SIM ON GROUND", "bool");
            onGroundNow = !!og;
        } catch (e) {}

        let sig = [deboardSt, boardSt, paxDeb, paxDebTot, coupled ? 1 : 0, jetway].join("|");
        let nowMs = Date.now();
        let changed = (sig !== lastGsxPushSig);
        // Push immediately on change, or every 1.5s while on ground / turnaround
        if (!changed && (!onGroundNow || (nowMs - lastGsxPushTs) < 1500)) {
            return;
        }
        lastGsxPushSig = sig;
        lastGsxPushTs = nowMs;

        try {
            let xhr = new XMLHttpRequest();
            xhr.open("POST", getApiBase() + "/gsx/state?_=" + nowMs, true);
            xhr.setRequestHeader("Content-Type", "application/json;charset=UTF-8");
            xhr.timeout = 1800;
            xhr.send(JSON.stringify({
                source: "coherent_lvar",
                deboarding_state: deboardSt,
                boarding_state: boardSt,
                pax_deboarding: paxDeb,
                pax_deboarding_total: paxDebTot,
                coupled: coupled,
                jetway_state: jetway
            }));
        } catch (e) {}
    }

    window.onToggleLiveGfxDropdown = function (key, e) {
        if (e && e.stopPropagation) e.stopPropagation();
        if (e && e.preventDefault) e.preventDefault();
        let wasOpen = (openDropdownKey === key);
        closeAllLiveGfxDropdowns();
        if (!wasOpen) {
            openDropdownKey = key;
            let menu = document.getElementById("lgfx-menu-" + key);
            if (menu) {
                menu.className = "lgfx-dropdown-menu";
            }
            let btn = document.getElementById("lgfx-ddbtn-" + key);
            if (btn && key !== "max_fps") {
                btn.className = stagedGfxValues.hasOwnProperty(key) ? "lgfx-dd-trigger open dirty" : "lgfx-dd-trigger open";
            }
            syncLiveGfxSelectsFromTelemetry();
        }
    };

    window.onSelectLiveGfxOption = function (key, rawVal, e) {
        if (e && e.stopPropagation) e.stopPropagation();
        if (e && e.preventDefault) e.preventDefault();
        let numVal = parseInt(rawVal, 10);
        if (isNaN(numVal)) return;

        if (numVal === Number(liveGfxValues[key])) {
            delete stagedGfxValues[key];
        } else {
            stagedGfxValues[key] = numVal;
        }
        if (key === "max_fps") {
            let inp = document.getElementById("lgfx-input-max_fps");
            if (inp) {
                inp.value = numVal > 0 ? String(numVal) : "OFF";
                if (document.activeElement === inp && inp.blur) {
                    inp.blur();
                }
            }
        }
        closeAllLiveGfxDropdowns();
        syncLiveGfxSelectsFromTelemetry();
    };

    window.onLiveGfxFpsFocus = function (inp) {
        if (!inp) return;
        let wrap = document.getElementById("lgfx-ctrl-max_fps");
        if (wrap) {
            wrap.className = wrap.className.replace(/\s*is-off\b/g, "");
        }
        if (String(inp.value || "").toUpperCase() === "OFF") {
            inp.value = "";
        } else if (inp.select) {
            try { inp.select(); } catch (e) {}
        }
    };

    window.onLiveGfxFpsBlur = function () {
        syncLiveGfxSelectsFromTelemetry();
    };

    window.onLiveGfxManualFpsInput = function (rawVal) {
        let strVal = String(rawVal || "").trim();
        let inp = document.getElementById("lgfx-input-max_fps");
        if (strVal.toUpperCase() === "OFF" || strVal === "0") {
            if (0 === Number(liveGfxValues.max_fps)) {
                delete stagedGfxValues.max_fps;
            } else {
                stagedGfxValues.max_fps = 0;
            }
            syncLiveGfxSelectsFromTelemetry();
            return;
        }
        let cleaned = strVal.replace(/[^0-9]/g, "");
        if (inp && inp.value !== cleaned) {
            inp.value = cleaned;
        }
        let numVal = parseInt(cleaned, 10);
        if (isNaN(numVal) || numVal <= 0) {
            return;
        }
        if (numVal === Number(liveGfxValues.max_fps)) {
            delete stagedGfxValues.max_fps;
        } else {
            stagedGfxValues.max_fps = numVal;
        }
        syncLiveGfxSelectsFromTelemetry();
    };

    window.onToggleLiveGfxPin = function (key, e) {
        if (e && e.stopPropagation) e.stopPropagation();
        if (e && e.preventDefault) e.preventDefault();
        let idx = pinnedGfxKeys.indexOf(key);
        let hintEl = document.getElementById("lgfx-footer-hint");
        if (idx !== -1) {
            if (pinnedGfxKeys.length <= 1) {
                return;
            }
            pinnedGfxKeys.splice(idx, 1);
        } else {
            if (pinnedGfxKeys.length >= 5) {
                if (hintEl) {
                    hintEl.style.color = "#fbbf24";
                    hintEl.innerHTML = pt("max_pins_reached") + ' (<span id="lgfx-pin-count">5</span>/5)';
                    setTimeout(function () {
                        if (hintEl) {
                            hintEl.style.color = "";
                            hintEl.innerHTML = '<span id="lgfx-pinned-label">' + pt("pinned_count_label") + '</span> <span id="lgfx-pin-count">' + pinnedGfxKeys.length + '</span>/5';
                        }
                    }, 1400);
                }
                return;
            }
            let nextPins = [];
            for (let i = 0; i < LIVE_GFX_KEYS.length; i++) {
                let k = LIVE_GFX_KEYS[i];
                if (k === key || pinnedGfxKeys.indexOf(k) !== -1) {
                    nextPins.push(k);
                }
            }
            pinnedGfxKeys = nextPins.slice(0, 5);
        }

        lastPinSaveTime = Date.now();
        renderPinnedPills();

        let xhr = new XMLHttpRequest();
        xhr.open("POST", getApiBase() + "/smart_lod/save_pins?_=" + Date.now(), true);
        xhr.setRequestHeader("Content-Type", "application/json;charset=UTF-8");
        xhr.timeout = 2000;
        xhr.send(JSON.stringify({ pins: pinnedGfxKeys }));
    };

    window.onResetLiveGfxItem = function (key, e) {
        if (e && e.stopPropagation) e.stopPropagation();
        if (e && e.preventDefault) e.preventDefault();
        if (!key || LIVE_GFX_KEYS.indexOf(key) === -1) return;

        closeAllLiveGfxDropdowns();

        delete stagedGfxValues[key];
        let profVal = (profileGfxValues[key] !== undefined && profileGfxValues[key] !== null) ? Number(profileGfxValues[key]) : Number(liveGfxValues[key]);
        liveGfxValues[key] = profVal;
        lastLiveGfxApplyTime = Date.now();

        if (key === "max_fps") {
            let inp = document.getElementById("lgfx-input-max_fps");
            if (inp) inp.value = profVal > 0 ? String(profVal) : "OFF";
        } else if (key === "clouds") {
            lastInCloudRed = false;
            lastInCloudBoost = false;
            let elCloudLiveVal = document.getElementById("cloud-recovery-live-val");
            if (elCloudLiveVal) {
                elCloudLiveVal.textContent = getQualityLabel(profVal).toUpperCase();
                elCloudLiveVal.style.color = "#38bdf8";
            }
        }

        renderPinnedPills();
        syncLiveGfxSelectsFromTelemetry();

        let xhr = new XMLHttpRequest();
        xhr.open("POST", getApiBase() + "/smart_lod/apply_live_graphics?_=" + Date.now(), true);
        xhr.setRequestHeader("Content-Type", "application/json;charset=UTF-8");
        xhr.timeout = 3000;
        xhr.onload = function () {
            setTimeout(pollTelemetry, 250);
        };
        xhr.send(JSON.stringify({
            is_vr: currentIsVr,
            reset_keys: [key],
            settings: {}
        }));
    };

    window.onApplyLiveGraphics = function (e) {
        if (e && e.stopPropagation) e.stopPropagation();
        if (e && e.preventDefault) e.preventDefault();

        closeAllLiveGfxDropdowns();

        let fpsInp = document.getElementById("lgfx-input-max_fps");
        if (fpsInp && !stagedGfxValues.hasOwnProperty("max_fps")) {
            let rawInp = String(fpsInp.value || "").trim();
            if (rawInp.toUpperCase() === "OFF" || rawInp === "0") {
                fpsInp.value = "OFF";
                if (0 !== Number(liveGfxValues.max_fps)) {
                    stagedGfxValues.max_fps = 0;
                }
            } else {
                let typedFps = parseInt(rawInp, 10);
                if (!isNaN(typedFps) && typedFps > 0) {
                    let clampedFps = Math.max(15, Math.min(240, typedFps));
                    fpsInp.value = String(clampedFps);
                    if (clampedFps !== Number(liveGfxValues.max_fps)) {
                        stagedGfxValues.max_fps = clampedFps;
                    }
                }
            }
        } else if (fpsInp && stagedGfxValues.hasOwnProperty("max_fps")) {
            let stFps = Number(stagedGfxValues.max_fps);
            if (stFps <= 0) {
                stagedGfxValues.max_fps = 0;
                fpsInp.value = "OFF";
            } else {
                let clampedSt = Math.max(15, Math.min(240, stFps));
                stagedGfxValues.max_fps = clampedSt;
                fpsInp.value = String(clampedSt);
            }
        }

        let payloadSettings = {};
        let prevClouds = Number(liveGfxValues.clouds);
        let stagedKeys = Object.keys(stagedGfxValues);
        if (stagedKeys.length > 0) {
            for (let i = 0; i < stagedKeys.length; i++) {
                let k = stagedKeys[i];
                let nv = Number(stagedGfxValues[k]);
                if (!isNaN(nv)) {
                    payloadSettings[k] = nv;
                    liveGfxValues[k] = nv;
                }
            }
        } else {
            for (let i = 0; i < LIVE_GFX_KEYS.length; i++) {
                let k = LIVE_GFX_KEYS[i];
                if (Number(liveGfxValues[k]) !== Number(profileGfxValues[k])) {
                    payloadSettings[k] = Number(liveGfxValues[k]);
                }
            }
        }
        let cloudsChanged = (payloadSettings.clouds !== undefined && Number(payloadSettings.clouds) !== prevClouds);
        stagedGfxValues = {};
        lastLiveGfxApplyTime = Date.now();

        if (cloudsChanged) {
            currentCloudRecovery = false;
            lastCloudRecoveryToggleTime = Date.now();
            lastInCloudRed = false;
            lastInCloudBoost = false;
            let btnCloud = document.getElementById("cloud-recovery-toggle-btn");
            let lblCloud = document.getElementById("cloud-recovery-btn-label");
            if (btnCloud) {
                btnCloud.className = "switch-btn switch-off";
                btnCloud.setAttribute("aria-checked", "false");
                if (lblCloud) lblCloud.textContent = "OFF";
            }
            let elCloudLiveVal = document.getElementById("cloud-recovery-live-val");
            if (elCloudLiveVal) {
                elCloudLiveVal.textContent = getQualityLabel(payloadSettings.clouds).toUpperCase();
                elCloudLiveVal.style.color = "#38bdf8";
            }
        }

        renderPinnedPills();
        syncLiveGfxSelectsFromTelemetry();

        let applyBtn = document.getElementById("lgfx-apply-btn");
        if (applyBtn) {
            applyBtn.className = "lgfx-apply-btn btn-applied";
            applyBtn.textContent = pt("applied_btn");
            setTimeout(function () {
                let ab = document.getElementById("lgfx-apply-btn");
                if (ab && Object.keys(stagedGfxValues).length === 0) {
                    ab.className = "lgfx-apply-btn";
                    ab.textContent = pt("apply_btn");
                }
            }, 1300);
        }

        let xhr = new XMLHttpRequest();
        xhr.open("POST", getApiBase() + "/smart_lod/apply_live_graphics?_=" + Date.now(), true);
        xhr.setRequestHeader("Content-Type", "application/json;charset=UTF-8");
        xhr.timeout = 3000;
        xhr.onload = function () {
            setTimeout(pollTelemetry, 250);
        };
        xhr.send(JSON.stringify({
            is_vr: currentIsVr,
            clouds_changed: cloudsChanged,
            settings: payloadSettings
        }));
    };

    function updateTelemetryUI(data) {
        if (!data) return;

        if (data.language) {
            applyPanelLanguage(data.language);
        }

        let prevIsVr = currentIsVr;
        currentIsVr = !!data.is_vr;
        syncTextSizeWithMode();
        let modeSwitched = (prevIsVr !== currentIsVr);
        let gfxChangedFromBackend = false;

        // 0. LIVE GRAPHICS & PINNED PILLS HEADER
        if (data.pinned_keys && Array.isArray(data.pinned_keys) && (Date.now() - lastPinSaveTime > 1500)) {
            pinnedGfxKeys = data.pinned_keys.slice(0, 5);
        }
        if (data.profile_graphics) {
            let pg = data.profile_graphics;
            for (let i = 0; i < LIVE_GFX_KEYS.length; i++) {
                let k = LIVE_GFX_KEYS[i];
                if (pg[k] !== undefined && pg[k] !== null) {
                    let nextPv = Number(pg[k]);
                    if (profileGfxValues[k] !== nextPv) {
                        profileGfxValues[k] = nextPv;
                        gfxChangedFromBackend = true;
                        if (modeSwitched) {
                            delete stagedGfxValues[k];
                        }
                    }
                }
            }
        }
        if (data.live_graphics && (Date.now() - lastLiveGfxApplyTime > 1500)) {
            let lg = data.live_graphics;
            for (let i = 0; i < LIVE_GFX_KEYS.length; i++) {
                let k = LIVE_GFX_KEYS[i];
                if (lg[k] !== undefined && lg[k] !== null) {
                    let nextLv = Number(lg[k]);
                    if (liveGfxValues[k] !== nextLv) {
                        liveGfxValues[k] = nextLv;
                        gfxChangedFromBackend = true;
                    }
                }
            }
        }

        // 1. SMART LOD REGULATION
        let lod = data.smart_lod || {};
        let isExtAutoFps = !!(lod.external_autofps || data.external_autofps);
        currentIsExtAutoFps = isExtAutoFps;
        let lodEnabled = !isExtAutoFps && ((lod.enabled !== undefined) ? !!lod.enabled : (data.smart_lod_enabled !== undefined ? !!data.smart_lod_enabled : false));
        let isProtectedManualTransition = isSmartLodToggling || isSliderDragging || isUserInteracting || (Date.now() - lastSmartLodToggleTime <= 2500);
        if (!isProtectedManualTransition) {
            currentLodActive = isExtAutoFps ? false : lodEnabled;
        }

        let lockMsg = document.getElementById("smart-lod-autofps-lock-msg");
        let controlsBox = document.getElementById("lod-controls-box");
        let btnLod = document.getElementById("smart-lod-toggle-btn");
        let lblLod = document.getElementById("smart-lod-btn-label");

        if (isExtAutoFps) {
            if (lockMsg) lockMsg.className = "";
            if (controlsBox) {
                controlsBox.style.opacity = "0.3";
                controlsBox.style.pointerEvents = "none";
                controlsBox.style.userSelect = "none";
            }
            if (btnLod) {
                btnLod.disabled = true;
                btnLod.className = "switch-btn switch-off";
                btnLod.setAttribute("aria-checked", "false");
                btnLod.style.opacity = "0.3";
                btnLod.style.pointerEvents = "none";
                btnLod.style.cursor = "not-allowed";
                if (lblLod) lblLod.textContent = pt("locked");
            }
        } else {
            if (lockMsg) lockMsg.className = "hidden";
            if (controlsBox) {
                controlsBox.style.opacity = "1";
                controlsBox.style.pointerEvents = "auto";
                controlsBox.style.userSelect = "auto";
            }
            if (btnLod) {
                btnLod.disabled = false;
                btnLod.style.opacity = "1";
                btnLod.style.pointerEvents = "auto";
                btnLod.style.cursor = "pointer";
                if (!isProtectedManualTransition) {
                    if (lodEnabled) {
                        btnLod.className = "switch-btn switch-on";
                        btnLod.setAttribute("aria-checked", "true");
                        if (lblLod) lblLod.textContent = "ON";
                    } else {
                        btnLod.className = "switch-btn switch-off";
                        btnLod.setAttribute("aria-checked", "false");
                        if (lblLod) lblLod.textContent = "OFF";
                    }
                }
            }
        }

        let sTlod = (lod.current_tlod !== undefined && lod.current_tlod !== null) ? lod.current_tlod : (data.smart_lod_tlod !== undefined ? data.smart_lod_tlod : 100);
        let sOlod = (lod.current_olod !== undefined && lod.current_olod !== null) ? lod.current_olod : (data.smart_lod_olod !== undefined ? data.smart_lod_olod : 100);

        currentTlodLive = Math.round(Number(sTlod) || 100);
        currentOlodLive = Math.round(Number(sOlod) || 100);

        let activeEl = document.activeElement;
        let isInputFocused = (activeEl && (activeEl.tagName === 'INPUT'));

        if (!isUserInteracting && !isInputFocused && !isSliderDragging) {
            if (currentLodActive) {
                let tlodFloorVal = lod.tlod_base !== undefined ? lod.tlod_base : 100;
                let tlodCruiseVal = lod.tlod_target !== undefined ? lod.tlod_target : 200;
                let tlodAltVal = lod.tlod_altitude !== undefined ? lod.tlod_altitude : 3000;

                let olodFloorVal = lod.olod_base !== undefined ? lod.olod_base : 100;
                let olodCruiseVal = lod.olod_target !== undefined ? lod.olod_target : 200;
                let olodAltVal = lod.olod_altitude !== undefined ? lod.olod_altitude : 3000;

                currentTlodFloor = tlodFloorVal;
                currentTlodCruise = tlodCruiseVal;
                currentTlodAlt = tlodAltVal;

                currentOlodFloor = olodFloorVal;
                currentOlodCruise = olodCruiseVal;
                currentOlodAlt = olodAltVal;

                if (tlodController) {
                    tlodController.updateUI(currentTlodFloor, currentTlodCruise);
                }
                let tAltInput = document.getElementById("tlod-alt-input");
                if (tAltInput && document.activeElement !== tAltInput) tAltInput.value = currentTlodAlt;

                if (olodController) {
                    olodController.updateUI(currentOlodFloor, currentOlodCruise);
                }
                let oAltInput = document.getElementById("olod-alt-input");
                if (oAltInput && document.activeElement !== oAltInput) oAltInput.value = currentOlodAlt;

                setAxisUiState("tlod", false, false);
                setAxisUiState("olod", false, false);
            } else {
                let nomTlod = lod.nominal_tlod !== undefined ? lod.nominal_tlod : (data.nominal_tlod || 100);
                let nomOlod = lod.nominal_olod !== undefined ? lod.nominal_olod : (data.nominal_olod || 100);

                let tlodFloorVal = (lod.tlod_base !== undefined) ? lod.tlod_base : nomTlod;
                let tlodCruiseVal = (lod.tlod_target !== undefined) ? lod.tlod_target : nomTlod;
                let tlodAltVal = (lod.tlod_altitude !== undefined) ? lod.tlod_altitude : 3000;

                let olodFloorVal = (lod.olod_base !== undefined) ? lod.olod_base : nomOlod;
                let olodCruiseVal = (lod.olod_target !== undefined) ? lod.olod_target : nomOlod;
                let olodAltVal = (lod.olod_altitude !== undefined) ? lod.olod_altitude : 3000;

                currentTlodFloor = tlodFloorVal;
                currentTlodCruise = tlodCruiseVal;
                currentTlodAlt = tlodAltVal;

                currentOlodFloor = olodFloorVal;
                currentOlodCruise = olodCruiseVal;
                currentOlodAlt = olodAltVal;

                if (tlodController) {
                    tlodController.updateUI(currentTlodFloor, currentTlodCruise);
                }
                let tAltInput = document.getElementById("tlod-alt-input");
                if (tAltInput && document.activeElement !== tAltInput) tAltInput.value = currentTlodAlt;

                if (olodController) {
                    olodController.updateUI(currentOlodFloor, currentOlodCruise);
                }
                let oAltInput = document.getElementById("olod-alt-input");
                if (oAltInput && document.activeElement !== oAltInput) oAltInput.value = currentOlodAlt;

                setAxisUiState("tlod", true, false);
                setAxisUiState("olod", true, false);
            }
        }

        // Auto Cloud Recovery UI & Live Cloud Quality badge update
        let cloudRec = (lod.cloud_recovery !== undefined) ? !!lod.cloud_recovery : (data.cloud_recovery !== undefined ? !!data.cloud_recovery : false);
        if (!isCloudRecoveryToggling && (Date.now() - lastCloudRecoveryToggleTime > 1200)) {
            currentCloudRecovery = cloudRec;
            let btnCloud = document.getElementById("cloud-recovery-toggle-btn");
            let lblCloud = document.getElementById("cloud-recovery-btn-label");
            if (btnCloud) {
                if (cloudRec) {
                    btnCloud.className = "switch-btn switch-on";
                    btnCloud.setAttribute("aria-checked", "true");
                    if (lblCloud) lblCloud.textContent = "ON";
                } else {
                    btnCloud.className = "switch-btn switch-off";
                    btnCloud.setAttribute("aria-checked", "false");
                    if (lblCloud) lblCloud.textContent = "OFF";
                }
            }
        }

        let cloudQualNum = (liveGfxValues.clouds !== undefined) ? Number(liveGfxValues.clouds) : 2;
        let cloudLbl = getQualityLabel(cloudQualNum).toUpperCase();
        let inCloudRed = !!(lod.in_cloud_reduction || data.in_cloud_reduction);
        let inCloudBoost = !!(lod.in_cloud_boost || data.in_cloud_boost);
        let elCloudLiveVal = document.getElementById("cloud-recovery-live-val");
        if (elCloudLiveVal) {
            elCloudLiveVal.textContent = cloudLbl;
            if (inCloudRed) {
                elCloudLiveVal.style.color = "#fbbf24";
            } else if (inCloudBoost) {
                elCloudLiveVal.style.color = "#10b981";
            } else {
                elCloudLiveVal.style.color = "#38bdf8";
            }
        }
        renderPinnedPills(inCloudRed, inCloudBoost);
        if (activeEfbTab === "graphics" || gfxChangedFromBackend || modeSwitched) {
            syncLiveGfxSelectsFromTelemetry();
        }

        // Update Smart LOD live tabular readout & background tab dot
        let elLiveTlod = document.getElementById("smart-lod-live-tlod");
        if (elLiveTlod) elLiveTlod.textContent = String(currentTlodLive);
        let elLiveOlod = document.getElementById("smart-lod-live-olod");
        if (elLiveOlod) elLiveOlod.textContent = String(currentOlodLive);

        // 2. LIVE PERFORMANCE & BACKGROUND RECORDING
        let perf = data.perf || {};
        let dispFps = (perf.displayed_fps !== undefined && perf.displayed_fps !== null) ? perf.displayed_fps : (data.displayed_fps || 0);
        let baseFps = (perf.fps !== undefined && perf.fps !== null) ? perf.fps : (data.base_fps || 0);
        let mtMs = (perf.main_thread_ms !== undefined && perf.main_thread_ms !== null) ? perf.main_thread_ms : (data.main_thread_ms || 0);
        let pacing = (perf.frame_pacing || "OPTIMAL").toUpperCase();

        let isRec = (data.blackbox_recording !== undefined) ? !!data.blackbox_recording : !!data.is_tracking;
        if (isRec && !wasRecording) {
            fpsHistory = [];
        }
        wasRecording = isRec;

        if (isRec && dispFps && dispFps > 0) {
            fpsHistory.push(Math.round(dispFps));
            if (fpsHistory.length > MAX_HISTORY_POINTS) {
                fpsHistory.shift();
            }
        }

        let perfDotState = "";
        if (isRec) {
            if (pacing === "OPTIMAL" || pacing === "FLUIDE") perfDotState = "emerald";
            else if (pacing === "ACCEPTABLE" || pacing === "CHARGE" || pacing === "CHARG\u00C9") perfDotState = "amber";
            else perfDotState = "red";
        }
        updateEfbTabStatusDots({
            lodActive: !!currentLodActive && !isExtAutoFps,
            perfState: perfDotState
        });

        lastPerfSnapshot = {
            perf: perf,
            data: data,
            dispFps: dispFps,
            baseFps: baseFps,
            mtMs: mtMs,
            pacing: pacing,
            isRec: isRec
        };

        // Performance Guard: skip Perf DOM reflows when PERF tab is hidden and monitoring is STOPPED
        if (activeEfbTab === "perf" || isRec) {
            renderPerfTelemetryDOM(lastPerfSnapshot);
        }

        // Update Graphics mode badge & active preset indicator
        let gfxModeBadge = document.getElementById("live-gfx-mode-badge");
        if (gfxModeBadge) {
            gfxModeBadge.textContent = currentIsVr ? "VR MODE" : "2D MODE";
            gfxModeBadge.className = currentIsVr ? "badge-tag badge-auto" : "badge-tag badge-man";
        }
        let gfxPresetEl = document.getElementById("live-gfx-preset-badge");
        if (gfxPresetEl) {
            let nomProf = (lod.nominal_profile || "").trim();
            gfxPresetEl.textContent = nomProf ? nomProf.toUpperCase() : "ACTIVE PROFILE";
        }

        // 5. DISPATCH ROTATION & BACKGROUND TURNAROUND OFP GENERATOR
        updateDispatchRotationUI(data.dispatch_rotation || null, data);

        // 6. v2.0.3: COMPACT VR/2D POST-LANDING DEBRIEF OVERLAY MODAL
        updateLiveLandingDebriefUI(data.live_landing_debrief || null);
    }

    let dismissedLandingDebriefId = "";
    let lastRenderedLandingDebriefId = "";

    function updateLiveLandingDebriefUI(brief) {
        let ov = document.getElementById("scx-landing-debrief-overlay");
        if (!ov) return;
        if (!brief || typeof brief !== "object" || !brief.id) {
            ov.classList.add("hidden");
            lastRenderedLandingDebriefId = "";
            return;
        }
        if (String(brief.id) === dismissedLandingDebriefId) {
            ov.classList.add("hidden");
            return;
        }
        if (String(brief.id) === lastRenderedLandingDebriefId && !ov.classList.contains("hidden")) {
            return;
        }
        lastRenderedLandingDebriefId = String(brief.id);

        let rwyEl = document.getElementById("scx-ld-runway");
        let wxEl = document.getElementById("scx-ld-wx-pill");
        let grdEl = document.getElementById("scx-ld-grade");
        let scrEl = document.getElementById("scx-ld-score");
        let fpmEl = document.getElementById("scx-ld-fpm");
        let qualEl = document.getElementById("scx-ld-qual");
        let gEl = document.getElementById("scx-ld-g");
        let tdzEl = document.getElementById("scx-ld-tdz");
        let axisEl = document.getElementById("scx-ld-axis");
        let stEl = document.getElementById("scx-ld-status");
        let cardEl = document.getElementById("scx-ld-card");

        let rwyTxt = ((brief.arr_icao || "") + (brief.runway_ident ? " " + brief.runway_ident : "")).trim() || "LANDING";
        if (rwyEl) rwyEl.textContent = rwyTxt;

        let wxLbl = String(brief.weather_label || "CALM");
        let wxBon = Number(brief.weather_bonus || 0);
        if (wxEl) {
            wxEl.textContent = wxBon > 0 ? (wxLbl + " +" + Math.round(wxBon)) : wxLbl;
            let wCol = String(brief.weather_color || "#94A3B8");
            wxEl.style.color = wCol;
            wxEl.style.borderColor = wCol;
        }

        let scNum = Number(brief.score);
        let gCol = (scNum >= 90) ? "#10B981" : ((scNum >= 80) ? "#38BDF8" : ((scNum >= 68) ? "#F59E0B" : "#EF4444"));
        if (grdEl) {
            grdEl.textContent = String(brief.grade || "-");
            grdEl.style.color = gCol;
        }
        if (scrEl) scrEl.textContent = Number.isFinite(scNum) ? (Math.round(scNum) + "%") : "--";
        if (cardEl) cardEl.style.borderColor = gCol;

        if (fpmEl) fpmEl.textContent = (brief.fpm != null) ? ("-" + Math.round(Number(brief.fpm)) + " fpm") : "--";
        if (qualEl) qualEl.textContent = String(brief.td_quality || "RATE").toUpperCase();
        if (gEl) gEl.textContent = (brief.g_force != null) ? (Number(brief.g_force).toFixed(2) + " G") : "--";
        if (tdzEl) tdzEl.textContent = (brief.tdz_distance_m != null) ? (Math.round(Number(brief.tdz_distance_m)) + " m") : "--";
        if (axisEl) {
            if (brief.centerline_offset_m != null) {
                let sBit = (brief.centerline_side && brief.centerline_side !== "C") ? (" " + brief.centerline_side) : "";
                axisEl.textContent = Number(brief.centerline_offset_m).toFixed(1) + " m" + sBit;
            } else {
                axisEl.textContent = "--";
            }
        }

        if (stEl) {
            if (brief.primary_alert) {
                stEl.textContent = "ALERT: " + String(brief.primary_alert);
                stEl.classList.add("is-alert");
            } else {
                let bits = [];
                if (brief.approach_status) bits.push(String(brief.approach_status));
                let bCnt = Number(brief.bounce_count || 0);
                bits.push(bCnt === 0 ? "0 bounce" : (bCnt + " bounce" + (bCnt > 1 ? "s" : "")));
                if (brief.rollout_dist_m != null) bits.push("Rollout " + Math.round(Number(brief.rollout_dist_m)) + " m");
                stEl.textContent = bits.join("  |  ");
                stEl.classList.remove("is-alert");
            }
        }
        ov.classList.remove("hidden");
    }

    window.onScxDismissLandingDebrief = function (ev) {
        if (ev && typeof ev.stopPropagation === "function") ev.stopPropagation();
        dismissedLandingDebriefId = lastRenderedLandingDebriefId || "__dismissed__";
        let ov = document.getElementById("scx-landing-debrief-overlay");
        if (ov) ov.classList.add("hidden");
    };

    let lastDispatchRotSig = "";
    let currentDispatchNextTargetIdx = 0;
    let userSelectedDispatchLegIdx = -1;
    let lastObservedActiveFlightLegIdx = -1;
    let lastAutoDispatchAnchorKey = "";
    let lastDispatchRotPayload = null;
    let isDispatchOfpRequestInFlight = false;
    let dispatchOverridesByLeg = {};
    let dispatchOverridesResetPending = {};

    function getNowUtcPlusMinsHhmm(minsOffset) {
        let offset = Number(minsOffset) || 0;
        if (lastDispatchRotPayload && lastDispatchRotPayload.sim_connected && typeof lastDispatchRotPayload.sim_zulu_minutes === "number") {
            let total = ((Math.round(lastDispatchRotPayload.sim_zulu_minutes) + offset) % 1440 + 1440) % 1440;
            let sh = String(Math.floor(total / 60));
            let sm = String(total % 60);
            if (sh.length < 2) sh = "0" + sh;
            if (sm.length < 2) sm = "0" + sm;
            return sh + ":" + sm;
        }
        let dt = new Date(Date.now() + offset * 60000);
        let hh = String(dt.getUTCHours());
        let mm = String(dt.getUTCMinutes());
        if (hh.length < 2) hh = "0" + hh;
        if (mm.length < 2) mm = "0" + mm;
        return hh + ":" + mm;
    }

    function getPlannedLegSchedHhmm(legIdx) {
        if (lastDispatchRotPayload && Array.isArray(lastDispatchRotPayload.legs)) {
            let lg = lastDispatchRotPayload.legs[legIdx];
            if (legIdx > 0 && lastDispatchRotPayload.sim_connected && typeof lastDispatchRotPayload.sim_zulu_minutes === "number") {
                let lp = lastDispatchRotPayload.live_punctuality || {};
                let bufMin = (typeof lp.remaining_turnaround_min === "number" && lp.remaining_turnaround_min > 0) ? lp.remaining_turnaround_min : 25;
                let simMin = ((Math.round(lastDispatchRotPayload.sim_zulu_minutes) % 1440) + 1440) % 1440;
                let minReal = (simMin + bufMin) % 1440;
                let schedMin = (lg && typeof lg.scheduled_std_min === "number") ? lg.scheduled_std_min : minReal;
                let diff = (((minReal - schedMin + 720) % 1440) + 1440) % 1440 - 720;
                let chosen = (diff > 0) ? minReal : schedMin;
                let ch = String(Math.floor(chosen / 60));
                let cm = String(chosen % 60);
                if (ch.length < 2) ch = "0" + ch;
                if (cm.length < 2) cm = "0" + cm;
                return ch + ":" + cm;
            }
            if (lg && (lg.scheduled_std_hhmm || lg.sched_dep_hhmm)) {
                return String(lg.scheduled_std_hhmm || lg.sched_dep_hhmm).replace(/Z$/i, "").trim();
            }
        }
        return getNowUtcPlusMinsHhmm(30);
    }

    function ensureLegOverrideEntry(legIdx) {
        let key = String(legIdx);
        if (!dispatchOverridesByLeg[key]) {
            let srvOv = (lastDispatchRotPayload && lastDispatchRotPayload.leg_overrides && lastDispatchRotPayload.leg_overrides[key]) || null;
            dispatchOverridesByLeg[key] = {
                eobt_mode: (srvOv && srvOv.eobt_mode) ? String(srvOv.eobt_mode) : "SCHED",
                dep_hhmm: (srvOv && srvOv.dep_hhmm) ? String(srvOv.dep_hhmm) : "",
                altn: (srvOv && srvOv.altn && srvOv.altn !== "AUTO") ? String(srvOv.altn) : "",
                ci: (srvOv && srvOv.ci && srvOv.ci !== "AUTO") ? String(srvOv.ci) : "",
                fl: (srvOv && srvOv.fl && srvOv.fl !== "AUTO") ? String(Math.round(Number(srvOv.fl) >= 1000 ? Number(srvOv.fl) / 100 : Number(srvOv.fl))) : "",
                dirty: false
            };
        }
        return dispatchOverridesByLeg[key];
    }

    function hasActiveOverridesForLeg(legIdx) {
        let ov = ensureLegOverrideEntry(legIdx);
        return !!(
            (ov.eobt_mode && ov.eobt_mode !== "SCHED") ||
            (ov.altn && ov.altn.length > 0) ||
            (ov.ci && ov.ci.length > 0) ||
            (ov.fl && ov.fl.length > 0)
        );
    }

    function resolveSelectedLegOfpBriefing(rot, legIdx) {
        if (!rot || !Array.isArray(rot.legs) || legIdx < 0 || legIdx >= rot.legs.length) return null;
        let lg = rot.legs[legIdx] || {};
        let depU = String(lg.dep_icao || "").toUpperCase();
        let arrU = String(lg.arr_icao || "").toUpperCase();
        if (!depU || !arrU) return null;

        if (rot.ofp_by_leg && rot.ofp_by_leg[String(legIdx)]) {
            let byLeg = rot.ofp_by_leg[String(legIdx)];
            if (String(byLeg.orig_icao || "").toUpperCase() === depU && String(byLeg.dest_icao || "").toUpperCase() === arrU) {
                return byLeg;
            }
        }
        if (rot.active_ofp && typeof rot.active_ofp === "object") {
            let ao = rot.active_ofp;
            if (String(ao.orig_icao || "").toUpperCase() === depU && String(ao.dest_icao || "").toUpperCase() === arrU) {
                return ao;
            }
        }
        return null;
    }

    const WIDEBODY_TURNAROUND_ICAOS = {
        A306: 1, A310: 1, A332: 1, A333: 1, A338: 1, A339: 1, A342: 1, A343: 1, A345: 1, A346: 1,
        A359: 1, A35K: 1, A388: 1,
        B742: 1, B744: 1, B748: 1, B74S: 1, B762: 1, B763: 1, B764: 1,
        B772: 1, B77L: 1, B77W: 1, B788: 1, B789: 1, B78X: 1,
        DC10: 1, IL96: 1, L101: 1, MD11: 1
    };

    function getActiveTurnaroundMin(rot) {
        let r = rot || lastDispatchRotPayload || {};
        let srvTurn = Number(r.turnaround_min || 0);
        if (srvTurn >= 15) return Math.round(srvTurn);
        let icaoU = String(r.icao_type || "").toUpperCase();
        if (icaoU && WIDEBODY_TURNAROUND_ICAOS[icaoU]) return 60;
        let nmU = String(r.aircraft_name || "").toUpperCase();
        if (/(A330|A340|A350|A380|747|767|777|787|MD-?11)/.test(nmU)) return 60;
        return 45;
    }

    function formatNumWithCommas(val) {
        let n = Math.round(Number(val) || 0);
        if (n <= 0) return "--";
        return String(n).replace(/\B(?=(\d{3})+(?!\d))/g, ",");
    }

    function formatNumWithCommasAllowZero(val) {
        let n = Math.round(Number(val));
        if (!isFinite(n) || n < 0) return "--";
        return String(n).replace(/\B(?=(\d{3})+(?!\d))/g, ",");
    }

    function triggerRemoteLegOfpGeneration(targetLegIdx) {
        if (isDispatchOfpRequestInFlight) return;
        let rot = lastDispatchRotPayload;
        if (!rot || !Array.isArray(rot.legs) || rot.legs.length === 0) return;
        let actFltIdx = (typeof rot.active_flight_leg_index === "number") ? rot.active_flight_leg_index : 0;
        let reqIdx = Number(targetLegIdx);
        // Strict 15L lock: NEVER allow SimBrief OFP generation on Completed or Future legs!
        if (reqIdx !== actFltIdx) return;
        let actLg = rot.legs[actFltIdx] || {};
        let actOooi = actLg.oooi || {};
        let curPh = String((rot.live_punctuality && rot.live_punctuality.phase) || actOooi.phase || "").toUpperCase();
        if (actOooi.in_min != null || actOooi.in_triggered === true || curPh === "COMPLETED") return;
        if (actOooi.off_min != null || curPh === "AIRBORNE" || curPh === "TAXI_IN") return;

        isDispatchOfpRequestInFlight = true;
        userSelectedDispatchLegIdx = reqIdx;

        let btn = document.getElementById("dispatch-next-ofp-btn");
        let lbl = document.getElementById("dispatch-next-ofp-btn-label");
        if (btn) {
            btn.className = "dispatch-ofp-btn is-generating";
        }
        if (lbl) {
            lbl.textContent = "GENERATING LEG " + (reqIdx + 1) + " OFP ON SIMBRIEF...";
        }

        let payload = {
            leg_index: reqIdx,
            eobt_mode: "SCHED"
        };

        let url = getApiBase() + "/dispatch/generate_leg_ofp?_=" + Date.now();
        let xhr = new XMLHttpRequest();
        xhr.open("POST", url, true);
        xhr.setRequestHeader("Content-Type", "application/json");
        xhr.timeout = 5000;
        xhr.onload = function () {
            isDispatchOfpRequestInFlight = false;
            pollTelemetry(true);
        };
        xhr.onerror = function () {
            isDispatchOfpRequestInFlight = false;
        };
        xhr.ontimeout = function () {
            isDispatchOfpRequestInFlight = false;
        };
        xhr.onabort = function () {
            isDispatchOfpRequestInFlight = false;
        };
        xhr.send(JSON.stringify(payload));
    }

    window.onGenerateNextLegOfpClick = function (e) {
        if (e) {
            e.preventDefault();
            e.stopPropagation();
        }
        triggerRemoteLegOfpGeneration(currentDispatchNextTargetIdx);
    };

    window.onBackToActiveLegClick = function (e) {
        if (e) {
            e.preventDefault();
            e.stopPropagation();
        }
        userSelectedDispatchLegIdx = -1;
        activePopoverClickKey = "";
        activePopoverHoverKey = "";
        if (lastDispatchRotPayload) {
            updateDispatchRotationUI(lastDispatchRotPayload, lastTelemetryParityRoot);
            scheduleMsfsHeightFit("legTab");
        }
    };

    window.onSelectDispatchLegChip = function (legIdx, e) {
        if (e) {
            e.preventDefault();
            e.stopPropagation();
        }
        let parsed = parseInt(legIdx, 10);
        if (!isNaN(parsed) && parsed >= 0) {
            userSelectedDispatchLegIdx = parsed;
            activePopoverClickKey = "";
            activePopoverHoverKey = "";
            if (lastDispatchRotPayload) {
                updateDispatchRotationUI(lastDispatchRotPayload, lastTelemetryParityRoot);
                scheduleMsfsHeightFit("legTab");
            }
        }
    };

    function formatWeightTonnesOrUnit(rawVal, unit) {
        let n = Number(rawVal) || 0;
        if (n <= 0) return "--";
        let u = String(unit || "KG").toUpperCase();
        if (u === "KG" && n >= 1000) {
            return (n / 1000).toFixed(1) + " T";
        }
        if (u === "LBS" && n >= 10000) {
            return (n / 1000).toFixed(1) + " KLB";
        }
        return formatNumWithCommas(n) + " " + u;
    }

    let isSyncSimClockInFlight = false;
    window.onSyncDispatchSimClock = function (e) {
        if (e) {
            e.preventDefault();
            e.stopPropagation();
        }
        if (isSyncSimClockInFlight) return;
        if (lastDispatchRotPayload && lastDispatchRotPayload.can_sync_to_sim === false) return;
        isSyncSimClockInFlight = true;
        let btn = document.getElementById("dispatch-vr-sync-sim-btn");
        if (btn) btn.textContent = "SYNCING...";
        let xhr = new XMLHttpRequest();
        xhr.open("POST", getApiBase() + "/dispatch/sync_sim_clock?_=" + Date.now(), true);
        xhr.setRequestHeader("Content-Type", "application/json");
        xhr.timeout = 4000;
        xhr.onload = function () {
            isSyncSimClockInFlight = false;
            if (btn) btn.textContent = "SYNC TO SIM";
            pollTelemetry();
        };
        xhr.onerror = function () {
            isSyncSimClockInFlight = false;
            if (btn) btn.textContent = "SYNC TO SIM";
        };
        xhr.ontimeout = function () {
            isSyncSimClockInFlight = false;
            if (btn) btn.textContent = "SYNC TO SIM";
        };
        xhr.send("{}");
    };

    // Sets the MSFS clock before the first departure: to the real UTC in REAL mode,
    // to the boarding window of the custom STD in CUSTOM mode.
    let isSetSimClockInFlight = false;
    window.onSetDispatchSimClock = function (e) {
        if (e) {
            e.preventDefault();
            e.stopPropagation();
        }
        if (isSetSimClockInFlight) return;
        isSetSimClockInFlight = true;
        let btn = document.getElementById("dispatch-vr-set-sim-clock-btn");
        let idleTxt = btn ? btn.textContent : "SET MSFS CLOCK";
        if (btn) btn.textContent = "SETTING...";
        let done = function () {
            isSetSimClockInFlight = false;
            if (btn) btn.textContent = idleTxt;
        };
        let xhr = new XMLHttpRequest();
        xhr.open("POST", getApiBase() + "/dispatch/set_sim_clock?_=" + Date.now(), true);
        xhr.setRequestHeader("Content-Type", "application/json");
        xhr.timeout = 4000;
        xhr.onload = function () {
            done();
            pollTelemetry();
        };
        xhr.onerror = done;
        xhr.ontimeout = done;
        xhr.send("{}");
    };

    let isReadyNowInFlight = false;
    window.onDispatchReadyNowClick = function (e) {
        if (e) {
            e.preventDefault();
            e.stopPropagation();
        }
        if (isReadyNowInFlight) return;
        isReadyNowInFlight = true;
        let btn = document.getElementById("dispatch-vr-ready-now-btn");
        if (btn) btn.textContent = "SNAPPING...";
        let xhr = new XMLHttpRequest();
        xhr.open("POST", getApiBase() + "/dispatch/ready_now?_=" + Date.now(), true);
        xhr.setRequestHeader("Content-Type", "application/json");
        xhr.timeout = 4000;
        xhr.onload = function () {
            isReadyNowInFlight = false;
            if (btn) btn.textContent = "READY NOW";
            pollTelemetry();
        };
        xhr.onerror = function () {
            isReadyNowInFlight = false;
            if (btn) btn.textContent = "READY NOW";
        };
        xhr.ontimeout = function () {
            isReadyNowInFlight = false;
            if (btn) btn.textContent = "READY NOW";
        };
        xhr.send("{}");
    };

    let isPauseActionInFlight = false;
    let isPanelPauseModalOpen = false;

    function syncPanelPauseModalVisibility(openFlag) {
        isPanelPauseModalOpen = Boolean(openFlag);
        let modal = document.getElementById("scx-pause-modal");
        if (!modal) return;
        if (!isPanelPauseModalOpen) {
            modal.className = "scx-pause-modal hidden";
            notifyHeight(true);
            scheduleMsfsHeightFit("pauseModalClose");
            return;
        }
        if (typeof window.sceneryxHideAllPopovers === "function") {
            window.sceneryxHideAllPopovers();
        }
        let rot = lastDispatchRotPayload || {};
        let lp = (rot && rot.live_punctuality && typeof rot.live_punctuality === "object") ? rot.live_punctuality : {};
        let pU = String(lp.phase || "").toUpperCase();
        let isAir = Boolean(rot.is_airborne_now || pU === "AIRBORNE");

        let ctxPill = document.getElementById("scx-pause-modal-ctx-pill");
        let optTimer = document.getElementById("scx-pause-opt-timer");
        let optSimLbl = document.getElementById("scx-pause-opt-sim-lbl");
        let optSimDesc = document.getElementById("scx-pause-opt-sim-desc");
        let optSave = document.getElementById("scx-pause-opt-save");
        let airNote = document.getElementById("scx-pause-airborne-note");

        if (ctxPill) {
            ctxPill.textContent = isAir ? "AIRBORNE" : "ON GROUND";
            ctxPill.className = isAir ? "scx-pause-ctx-pill is-airborne" : "scx-pause-ctx-pill";
        }
        if (optTimer) optTimer.className = isAir ? "scx-pause-opt-btn hidden" : "scx-pause-opt-btn";
        if (optSave) optSave.className = isAir ? "scx-pause-opt-btn hidden" : "scx-pause-opt-btn";
        let saveFuelEl = document.getElementById("scx-pause-opt-save-fuel");
        if (saveFuelEl) {
            let liveFkP = (rot && rot.live_fuel_kg != null && isFinite(Number(rot.live_fuel_kg)))
                ? Number(rot.live_fuel_kg)
                : ((rot && rot.saved_fuel_kg != null && isFinite(Number(rot.saved_fuel_kg)))
                    ? Number(rot.saved_fuel_kg)
                    : ((rot && rot.end_of_leg_fuel_kg != null && isFinite(Number(rot.end_of_leg_fuel_kg))) ? Number(rot.end_of_leg_fuel_kg) : null));
            if (!isAir && liveFkP !== null && liveFkP > 0) {
                saveFuelEl.textContent = "Saved Remaining Fuel: " + formatNumWithCommas(Math.round(liveFkP)) + " KG";
                saveFuelEl.className = "scx-pause-save-fuel";
            } else {
                saveFuelEl.textContent = "";
                saveFuelEl.className = "scx-pause-save-fuel hidden";
            }
        }
        if (airNote) airNote.className = isAir ? "scx-pause-airborne-note" : "scx-pause-airborne-note hidden";
        if (optSimLbl) optSimLbl.textContent = isAir ? "FREEZE FLIGHT & TIMER" : "FREEZE SIM & TIMER";
        if (optSimDesc) {
            optSimDesc.textContent = isAir
                ? "Trigger full MSFS simulation pause and shift arrival target on resume."
                : "Trigger full MSFS simulation pause and freeze rotation timers.";
        }
        modal.className = "scx-pause-modal";
        notifyHeight(true);
        scheduleMsfsHeightFit("pauseModalOpen");
    }

    window.onClosePanelPauseModal = function (e) {
        if (e) {
            if (typeof e.preventDefault === "function") e.preventDefault();
            if (typeof e.stopPropagation === "function") e.stopPropagation();
        }
        syncPanelPauseModalVisibility(false);
    };

    window.onConfirmPanelPauseMode = function (mode, e) {
        if (e) {
            if (typeof e.preventDefault === "function") e.preventDefault();
            if (typeof e.stopPropagation === "function") e.stopPropagation();
        }
        if (isPauseActionInFlight) return;
        syncPanelPauseModalVisibility(false);
        isPauseActionInFlight = true;
        let btn = document.getElementById("dispatch-vr-pause-btn");
        if (btn) btn.textContent = "PAUSING...";
        let cleanMode = String(mode || "timer_only").trim().toLowerCase();
        let xhr = new XMLHttpRequest();
        xhr.open("POST", getApiBase() + "/dispatch/pause?_=" + Date.now(), true);
        xhr.setRequestHeader("Content-Type", "application/json");
        xhr.timeout = 4000;
        xhr.onload = function () {
            isPauseActionInFlight = false;
            try {
                let parsed = JSON.parse(xhr.responseText || "{}");
                if (parsed && parsed.rotation && parsed.rotation.has_rotation) {
                    updateDispatchRotationUI(parsed.rotation, lastTelemetryParityRoot);
                    return;
                }
            } catch (ex) {}
            pollTelemetry();
        };
        xhr.onerror = function () {
            isPauseActionInFlight = false;
            if (btn) btn.textContent = "PAUSE";
        };
        xhr.ontimeout = function () {
            isPauseActionInFlight = false;
            if (btn) btn.textContent = "PAUSE";
        };
        xhr.send(JSON.stringify({ mode: cleanMode }));
    };

    window.onDispatchResumeClick = function (e) {
        if (e) {
            if (typeof e.preventDefault === "function") e.preventDefault();
            if (typeof e.stopPropagation === "function") e.stopPropagation();
        }
        if (isPauseActionInFlight) return;
        if (typeof window.sceneryxHideAllPopovers === "function") {
            window.sceneryxHideAllPopovers();
        }
        isPauseActionInFlight = true;
        let btn = document.getElementById("dispatch-vr-pause-btn");
        if (btn) btn.textContent = "RESUMING...";
        let xhr = new XMLHttpRequest();
        xhr.open("POST", getApiBase() + "/dispatch/resume?_=" + Date.now(), true);
        xhr.setRequestHeader("Content-Type", "application/json");
        xhr.timeout = 4000;
        xhr.onload = function () {
            isPauseActionInFlight = false;
            try {
                let parsed = JSON.parse(xhr.responseText || "{}");
                if (parsed && parsed.rotation && parsed.rotation.has_rotation) {
                    updateDispatchRotationUI(parsed.rotation, lastTelemetryParityRoot);
                    return;
                }
            } catch (ex) {}
            pollTelemetry();
        };
        xhr.onerror = function () {
            isPauseActionInFlight = false;
            if (btn) btn.textContent = "RESUME";
        };
        xhr.ontimeout = function () {
            isPauseActionInFlight = false;
            if (btn) btn.textContent = "RESUME";
        };
        xhr.send("{}");
    };

    window.onDispatchPauseOrResumeClick = function (e) {
        if (e) {
            if (typeof e.preventDefault === "function") e.preventDefault();
            if (typeof e.stopPropagation === "function") e.stopPropagation();
        }
        if (typeof window.sceneryxHideAllPopovers === "function") {
            window.sceneryxHideAllPopovers();
        }
        let rot = lastDispatchRotPayload || {};
        let lp = (rot && rot.live_punctuality && typeof rot.live_punctuality === "object") ? rot.live_punctuality : {};
        let stU = String(lp.status || "").toUpperCase();
        let isPausedNow = Boolean(rot.on_break || rot.rotation_paused || stU === "PAUSED" || stU === "ON_HOLD");
        if (isPausedNow) {
            window.onDispatchResumeClick(e);
            return;
        }
        let phU = String(lp.phase || "").toUpperCase();
        let isAirNow = Boolean(rot.is_airborne_now || phU === "AIRBORNE");
        if (isAirNow) {
            // 17E: 1-click airborne Pause/Resume toggle (no intermediate modal!)
            window.onConfirmPanelPauseMode("full_sim", e);
        } else {
            syncPanelPauseModalVisibility(!isPanelPauseModalOpen);
        }
    };
    window.onDispatchHoldClick = window.onDispatchPauseOrResumeClick;

    window.onGenerateSpecificLegOfpClick = window.onSelectDispatchLegChip;

    function fmtMinsCompact(mins) {
        let m = Math.max(0, Math.round(Number(mins) || 0));
        if (m < 60) return m + "m";
        let h = Math.floor(m / 60);
        let r = m % 60;
        return h + "h " + (r < 10 ? "0" : "") + r + "m";
    }

    function fmtUtcMinHhmm(totalMin) {
        let m = ((Math.round(Number(totalMin)) % 1440) + 1440) % 1440;
        let hh = String(Math.floor(m / 60));
        let mm = String(m % 60);
        return (hh.length < 2 ? "0" : "") + hh + ":" + (mm.length < 2 ? "0" : "") + mm;
    }

    function circularMinDiffJs(aMin, bMin) {
        let d = ((Math.round(aMin) - Math.round(bMin)) % 1440 + 1440) % 1440;
        if (d > 720) d -= 1440;
        return d;
    }

    function hhmmToMinJs(str) {
        let m = /^\s*(\d{1,2}):?(\d{2})/.exec(String(str || ""));
        if (!m) return null;
        let v = parseInt(m[1], 10) * 60 + parseInt(m[2], 10);
        return isNaN(v) ? null : (v % 1440);
    }

    // Local-minus-Zulu offset (minutes) parsed from a "HH:MMZ / HH:MML" string, or null
    function zuluLocalOffsetJs(fmtStr) {
        let m = /(\d{1,2}):(\d{2})\s*Z\s*\/\s*(\d{1,2}):(\d{2})\s*L/i.exec(String(fmtStr || ""));
        if (!m) return null;
        let z = parseInt(m[1], 10) * 60 + parseInt(m[2], 10);
        let l = parseInt(m[3], 10) * 60 + parseInt(m[4], 10);
        let off = ((l - z) % 1440 + 1440) % 1440;
        return (off > 720) ? (off - 1440) : off;
    }

    // Fills one estimated / actual row under a route-stage airport (DEP or ARR). hhmm empty -> row hidden.
    function setRouteEstRow(side, lbl, hhmm, schedHhmm, offsetMin) {
        let rowEl = document.getElementById("active-leg-" + side + "-est-row");
        if (!rowEl) return;
        let estMin = hhmmToMinJs(hhmm);
        if (estMin === null) {
            rowEl.className = "alh-trow is-est" + (side === "arr" ? " is-right" : "") + " hidden";
            return;
        }
        let txt = fmtUtcMinHhmm(estMin) + "Z";
        if (offsetMin !== null) {
            txt += " / " + fmtUtcMinHhmm(estMin + offsetMin) + "L";
        }
        let tEl = document.getElementById("active-leg-" + side + "-est-time");
        if (tEl) tEl.textContent = txt;
        let lEl = document.getElementById("active-leg-" + side + "-est-lbl");
        if (lEl) lEl.textContent = lbl;
        let dEl = document.getElementById("active-leg-" + side + "-est-delta");
        let schedMin = hhmmToMinJs(schedHhmm);
        if (dEl) {
            if (schedMin === null) {
                dEl.className = "alh-tdelta hidden";
                dEl.textContent = "";
            } else {
                let d = circularMinDiffJs(estMin, schedMin);
                let cls = (d < -15) ? " is-early" : ((d <= 15) ? " is-ok" : ((d > 30) ? " is-severe" : " is-delay"));
                dEl.textContent = (d > 0 ? "+" : "") + d + "M";
                dEl.className = "alh-tdelta" + cls;
            }
        }
        rowEl.className = "alh-trow is-est" + (side === "arr" ? " is-right" : "");
    }

    function haversineNmJs(lat1, lon1, lat2, lon2) {
        let r = 3440.065;
        let toRad = Math.PI / 180;
        let dp = (lat2 - lat1) * toRad;
        let dl = (lon2 - lon1) * toRad;
        let p1 = lat1 * toRad;
        let p2 = lat2 * toRad;
        let a = Math.sin(dp / 2) * Math.sin(dp / 2) + Math.cos(p1) * Math.cos(p2) * Math.sin(dl / 2) * Math.sin(dl / 2);
        return 2 * r * Math.asin(Math.min(1, Math.sqrt(Math.max(0, a))));
    }

    function getCoherentFallbackSimClockAndFlight() {
        let out = { zuluMin: null, onGround: null, gsKts: null, lat: null, lon: null };
        if (!isCoherentSimVarReady()) return out;
        try {
            let zSec = SimVar.GetSimVarValue("E:ZULU TIME", "seconds");
            if (typeof zSec === "number" && !isNaN(zSec) && zSec >= 0) {
                out.zuluMin = Math.floor((Math.round(zSec) % 86400) / 60) % 1440;
            }
            let og = SimVar.GetSimVarValue("SIM ON GROUND", "bool");
            if (og !== null && og !== undefined) out.onGround = !!og;
            let gs = SimVar.GetSimVarValue("GROUND VELOCITY", "knots");
            if (typeof gs === "number" && !isNaN(gs)) out.gsKts = gs;
            let lat = SimVar.GetSimVarValue("PLANE LATITUDE", "degrees");
            let lon = SimVar.GetSimVarValue("PLANE LONGITUDE", "degrees");
            if (typeof lat === "number" && !isNaN(lat) && typeof lon === "number" && !isNaN(lon) && (Math.abs(lat) > 0.001 || Math.abs(lon) > 0.001)) {
                out.lat = lat;
                out.lon = lon;
            }
        } catch (e) {}
        return out;
    }

    function fmtMinsUpper(mins) {
        let m = Math.max(0, Math.round(Number(mins) || 0));
        if (m < 60) return m + "M";
        let h = Math.floor(m / 60);
        let r = m % 60;
        return h + "H " + (r < 10 ? "0" : "") + r + "M";
    }

    function computeHeroCountdownModel(rot, legs, actFltIdx) {
        let lp = (rot && rot.live_punctuality && typeof rot.live_punctuality === "object") ? rot.live_punctuality : {};
        let curLg = (legs && legs[actFltIdx]) || (legs && legs[0]) || {};
        let oooi = curLg.oooi || {};
        let depIc = String(curLg.dep_icao || "----").toUpperCase();
        let arrIc = String(curLg.arr_icao || "----").toUpperCase();
        let schedStdMin = (typeof curLg.effective_std_min === "number") ? curLg.effective_std_min : ((typeof curLg.scheduled_std_min === "number") ? curLg.scheduled_std_min : null);
        let schedStaMin = (typeof curLg.effective_sta_min === "number") ? curLg.effective_sta_min : ((typeof curLg.scheduled_sta_min === "number") ? curLg.scheduled_sta_min : null);
        let schedStdHhmm = String(curLg.effective_std_hhmm || curLg.scheduled_std_hhmm || curLg.sched_dep_hhmm || lp.effective_std_hhmm || lp.sched_std_hhmm || "");
        let schedStaHhmm = String(curLg.effective_sta_hhmm || curLg.scheduled_sta_hhmm || lp.effective_sta_hhmm || lp.sched_sta_hhmm || "");

        // Resolve live Zulu clock: backend SimConnect FIRST; only query CoherentGT SimVar if backend Zulu is absent and SimVar.IsReady()
        let effZuluMin = null;
        if (typeof rot.sim_zulu_minutes === "number" && !isNaN(rot.sim_zulu_minutes)) {
            effZuluMin = ((Math.round(rot.sim_zulu_minutes) % 1440) + 1440) % 1440;
        }
        let coh = (effZuluMin === null) ? getCoherentFallbackSimClockAndFlight() : { zuluMin: null, onGround: null, gsKts: null, lat: null, lon: null };
        if (effZuluMin === null && coh.zuluMin !== null) {
            effZuluMin = coh.zuluMin;
        }
        let timeModeU = String(rot.time_mode || "REAL").toUpperCase();
        let simLive = !!(rot.sim_connected || rot.simconnect_connected || coh.zuluMin !== null);
        if (effZuluMin === null && rot.schedule_anchored && !rot.sim_clock_pending && (timeModeU === "REAL" || simLive)) {
            let nowDt = new Date();
            effZuluMin = nowDt.getUTCHours() * 60 + nowDt.getUTCMinutes();
        }

        // Determine operational phase (trust backend OOOI, enhance with CoherentGT live airborne fallback if backend zulu was null)
        let phase = String(lp.phase || curLg.phase || "PREFLIGHT").toUpperCase();
        if (oooi.in_min !== null && oooi.in_min !== undefined) {
            phase = "COMPLETED";
        } else if (phase !== "AIRBORNE" && phase !== "TAXI_IN" && coh.onGround === false && coh.gsKts !== null && coh.gsKts >= 55) {
            phase = "AIRBORNE";
        } else if (phase === "SCHEDULED") {
            phase = (actFltIdx > 0) ? "TURNAROUND" : "PREFLIGHT";
        }

        // Unified PAUSED state (ground timer_only / full_sim / save_end_duty OR airborne full_sim)
        let stUp = String(lp.status || "").toUpperCase();
        let hmUp = String(lp.hero_mode || "").toUpperCase();
        let isPausedState = Boolean(rot.on_break || rot.rotation_paused || stUp === "PAUSED" || stUp === "ON_HOLD" || hmUp === "PAUSED" || hmUp === "ON_HOLD");
        if (isPausedState && phase !== "COMPLETED") {
            let pTitle = sanitizeCoherentText(lp.hero_title || "ROTATION PAUSED");
            return {
                phase: "PAUSED",
                stateClass: "is-paused",
                badgeText: "PAUSED",
                heroText: pTitle,
                estLine: pTitle,
                estLabel: "",
                estHhmm: "",
                schedHhmm: "",
                collapsedSummary: sanitizeCoherentText("L" + (actFltIdx + 1) + " " + depIc + " -> " + arrIc + " | PAUSED")
            };
        }

        // SIM clock pending before cockpit spawn
        if (rot.sim_clock_pending && effZuluMin === null) {
            return {
                phase: "STANDBY",
                stateClass: "is-standby",
                badgeText: "AWAITING SIM",
                heroText: "SIM CLOCK (+30M)",
                estLine: "AUTO-ANCHORS IN COCKPIT",
                estLabel: "",
                estHhmm: "",
                schedHhmm: "",
                collapsedSummary: "L" + (actFltIdx + 1) + " " + depIc + " -> " + arrIc + " | SIM +30M"
            };
        }

        let deltaMin = null;
        let heroText = String(lp.hero_title || "").trim();
        let estLabel = String(lp.est_label || "").trim();
        let estHhmm = "";
        let schedHhmm = "";
        let estLine = "";
        let taxiInMin = (typeof lp.taxi_in_min === "number" && lp.taxi_in_min >= 4) ? Math.round(lp.taxi_in_min) : 8;

        if (phase === "COMPLETED") {
            let inStr = oooi.in_hhmm || lp.est_gate_hhmm || lp.eta_hhmm || (effZuluMin !== null ? fmtUtcMinHhmm(effZuluMin) : "");
            let isFinalLeg = (actFltIdx >= (legs ? legs.length : 1) - 1);
            if (!heroText) {
                heroText = inStr
                    ? ((isFinalLeg ? "ROTATION COMPLETE - IN " : "ARRIVED - IN ") + inStr + "Z")
                    : (isFinalLeg ? "ROTATION COMPLETE" : "ARRIVED");
            }
            estLabel = "ACT";
            estHhmm = inStr;
            schedHhmm = schedStaHhmm;
            estLine = inStr ? ("ACT " + inStr + "Z") : "ARRIVED";
            if (typeof lp.delta_min === "number" && lp.status && lp.status !== "PENDING") {
                deltaMin = lp.delta_min;
            }
        } else if (phase === "AIRBORNE") {
            schedHhmm = schedStaHhmm;
            let remNm = (typeof lp.remaining_nm === "number") ? lp.remaining_nm : null;
            let remGateMin = (typeof lp.gate_remaining_min === "number") ? lp.gate_remaining_min : ((typeof lp.remaining_min === "number") ? lp.remaining_min : null);
            estHhmm = lp.est_gate_hhmm || lp.eta_hhmm || lp.est_time_hhmm || "";
            if (remNm === null && coh.lat !== null && coh.lon !== null && typeof curLg.arr_lat === "number" && typeof curLg.arr_lon === "number") {
                remNm = Math.round(haversineNmJs(coh.lat, coh.lon, curLg.arr_lat, curLg.arr_lon));
            }
            if (remGateMin === null && remNm !== null && coh.gsKts !== null && coh.gsKts >= 60) {
                let rawMin = (remNm / Math.max(120, coh.gsKts)) * 60;
                let distFac = Math.max(0, Math.min(1, (remNm - 5) / 30));
                remGateMin = Math.max(1, Math.round(rawMin + (6.0 * distFac) + taxiInMin));
            }
            if (effZuluMin !== null && remGateMin !== null && !estHhmm) {
                estHhmm = fmtUtcMinHhmm(effZuluMin + remGateMin);
            }
            if (effZuluMin !== null && remGateMin === null && schedStaMin !== null) {
                let dSta = circularMinDiffJs(schedStaMin, effZuluMin);
                remGateMin = Math.max(0, dSta);
                if (!estHhmm) estHhmm = (dSta >= 0) ? schedStaHhmm : fmtUtcMinHhmm(effZuluMin);
            }
            if (typeof lp.delta_min === "number" && lp.status && lp.status !== "PENDING") {
                deltaMin = lp.delta_min;
            } else if (effZuluMin !== null && remGateMin !== null && schedStaMin !== null) {
                deltaMin = circularMinDiffJs((effZuluMin + remGateMin) % 1440, schedStaMin);
            }
            if (!heroText) {
                if (remGateMin !== null) {
                    heroText = "GATE IN " + fmtMinsUpper(remGateMin) + (remNm !== null ? (" (" + Math.round(remNm) + " NM)") : "");
                } else {
                    heroText = remNm !== null ? ("AIRBORNE (" + Math.round(remNm) + " NM)") : "AIRBORNE";
                }
            }
            estLabel = "EST GATE";
            estLine = estHhmm ? ("EST GATE " + estHhmm + "Z") : "";
        } else if (phase === "TAXI_IN") {
            schedHhmm = schedStaHhmm;
            let remTaxi = (typeof lp.gate_remaining_min === "number") ? lp.gate_remaining_min : ((typeof lp.remaining_min === "number" && lp.remaining_min > 0) ? lp.remaining_min : taxiInMin);
            estHhmm = lp.est_gate_hhmm || lp.eta_hhmm || (effZuluMin !== null ? fmtUtcMinHhmm(effZuluMin + remTaxi) : "");
            if (!heroText) {
                heroText = "TAXI TO GATE (~" + Math.max(1, Math.round(remTaxi)) + "M)";
            }
            estLabel = "EST GATE";
            estLine = estHhmm ? ("EST GATE " + estHhmm + "Z") : "";
            if (typeof lp.delta_min === "number" && lp.status && lp.status !== "PENDING") {
                deltaMin = lp.delta_min;
            } else if (effZuluMin !== null && schedStaMin !== null) {
                deltaMin = circularMinDiffJs((effZuluMin + remTaxi) % 1440, schedStaMin);
            }
        } else if (phase === "TAXI_OUT") {
            schedHhmm = schedStaHhmm;
            estHhmm = lp.est_gate_hhmm || lp.eta_hhmm || schedStaHhmm || "";
            if (!heroText) heroText = "TAXI OUT";
            estLabel = "EST GATE";
            estLine = estHhmm ? ("EST GATE " + estHhmm + "Z") : (oooi.out_hhmm ? ("ACT " + oooi.out_hhmm + "Z") : "");
            if (typeof lp.delta_min === "number" && lp.status && lp.status !== "PENDING") {
                deltaMin = lp.delta_min;
            }
        } else {
            // Ground: PREFLIGHT or TURNAROUND — strictly synchronized with canonical active_prep_remaining_min!
            schedHhmm = schedStdHhmm;
            let canonPrep = (typeof lp.active_prep_remaining_min === "number")
                ? lp.active_prep_remaining_min
                : ((typeof rot.active_prep_remaining_min === "number") ? rot.active_prep_remaining_min : null);
            let cdMin = (canonPrep !== null) ? Math.max(0, canonPrep) : ((typeof lp.countdown_min === "number") ? lp.countdown_min : null);
            let ovMin = (canonPrep !== null && canonPrep < 0) ? Math.abs(canonPrep) : ((typeof lp.overdue_min === "number") ? lp.overdue_min : 0);
            let remTurn = (canonPrep !== null) ? Math.max(0, canonPrep) : ((typeof lp.remaining_turnaround_min === "number") ? lp.remaining_turnaround_min : null);
            estHhmm = lp.est_time_hhmm || lp.projected_eobt_hhmm || "";

            if (canonPrep === null && effZuluMin !== null && schedStdMin !== null) {
                let diffToStd = circularMinDiffJs(schedStdMin, effZuluMin);
                if (cdMin === null) {
                    if (diffToStd >= 0) {
                        cdMin = diffToStd;
                        ovMin = 0;
                    } else {
                        cdMin = 0;
                        ovMin = -diffToStd;
                    }
                }
                if (remTurn === null) remTurn = Math.max(0, diffToStd);
                if (!estHhmm) {
                    estHhmm = (diffToStd >= 0) ? schedStdHhmm : fmtUtcMinHhmm(effZuluMin);
                }
                if (typeof lp.delta_min === "number" && lp.status && lp.status !== "PENDING") {
                    deltaMin = lp.delta_min;
                } else {
                    deltaMin = (diffToStd >= 0) ? 0 : -diffToStd;
                }
            } else if (canonPrep !== null) {
                if (!estHhmm) estHhmm = schedStdHhmm;
                deltaMin = (typeof lp.delta_min === "number" && lp.status && lp.status !== "PENDING") ? lp.delta_min : ovMin;
            } else if (schedStdHhmm) {
                estHhmm = schedStdHhmm;
            }

            if (phase === "TURNAROUND" && remTurn !== null) {
                if (!heroText) {
                    if (ovMin > 0) heroText = "TURNAROUND OVERDUE +" + fmtMinsUpper(ovMin);
                    else if (remTurn === 0) heroText = "TURNAROUND - DUE NOW";
                    else heroText = "TURNAROUND - " + fmtMinsUpper(remTurn) + " LEFT";
                }
                if (estHhmm && schedStdHhmm && estHhmm !== schedStdHhmm) {
                    estLabel = "EST STD";
                    estLine = "EST STD " + estHhmm + "Z";
                } else {
                    estLabel = "NEXT STD";
                    estLine = (estHhmm || schedStdHhmm) ? ("NEXT STD " + (estHhmm || schedStdHhmm) + "Z") : "";
                }
            } else {
                if (!heroText) {
                    if (ovMin > 0) {
                        heroText = "PUSHBACK OVERDUE +" + fmtMinsUpper(ovMin);
                    } else if (cdMin !== null) {
                        heroText = (cdMin === 0) ? "PUSHBACK DUE NOW" : ("PUSHBACK IN " + fmtMinsUpper(cdMin));
                    } else {
                        heroText = schedStdHhmm ? ("TARGET PUSHBACK " + schedStdHhmm + "Z") : "PREFLIGHT";
                    }
                }
                if (ovMin > 0 && estHhmm) {
                    estLabel = "EST DEP";
                    estLine = "EST DEP " + estHhmm + "Z";
                } else if (schedStdHhmm) {
                    estLabel = "TARGET";
                    estLine = "TARGET " + schedStdHhmm + "Z";
                }
            }
        }

        // Dynamic color state & single uppercase punctuality badge (IATA A14/A15 standard: -15..+15m = ON TIME)
        let stateClass = "is-preflight";
        let badgeText = "PREFLIGHT";
        if (deltaMin !== null) {
            let d = Math.round(deltaMin);
            if (d < -15) {
                stateClass = "is-early";
                badgeText = "EARLY " + d + "M";
            } else if (d <= 15) {
                stateClass = "is-on-time";
                badgeText = "ON TIME";
            } else if (d > 30) {
                stateClass = "is-severe-delay";
                badgeText = "DELAY +" + d + "M";
            } else {
                stateClass = "is-delay";
                badgeText = "DELAY +" + d + "M";
            }
        } else if (!simLive && !schedStdHhmm) {
            stateClass = "is-standby";
            badgeText = "STANDBY";
        }

        // Route-stage estimated / actual times (DEP = EST or OUT, ARR = EST or IN), compared with scheduled in the render step
        let actOutH = String(oooi.out_hhmm || oooi.actual_out_zulu || "").trim();
        let actInH = String(oooi.in_hhmm || oooi.actual_in_zulu || "").trim();
        let phAirborne = (phase === "AIRBORNE" || phase === "TAXI_IN" || phase === "TAXI_OUT");
        let phGround = !(phAirborne || phase === "COMPLETED");
        let estDepOut = actOutH || (phGround ? estHhmm : "");
        let estArrOut = actInH || ((phAirborne || phase === "COMPLETED") ? estHhmm : "");
        if (!estArrOut && phGround && estHhmm && schedStdMin !== null && schedStaMin !== null) {
            let estDepMin = hhmmToMinJs(estHhmm);
            if (estDepMin !== null) {
                estArrOut = fmtUtcMinHhmm(schedStaMin + circularMinDiffJs(estDepMin, schedStdMin));
            }
        }

        heroText = sanitizeCoherentText(heroText || "PREFLIGHT");
        let colSummary = "L" + (actFltIdx + 1) + " " + depIc + " -> " + arrIc + " | " + heroText + " | " + badgeText;
        return {
            phase: phase,
            stateClass: stateClass,
            badgeText: badgeText,
            heroText: heroText,
            estLine: sanitizeCoherentText(estLine),
            estLabel: estLabel,
            estHhmm: estHhmm,
            schedHhmm: schedHhmm,
            estDepOut: estDepOut,
            estDepIsActual: !!actOutH,
            estArrOut: estArrOut,
            estArrIsActual: Boolean(actInH || phase === "COMPLETED"),
            collapsedSummary: sanitizeCoherentText(colSummary)
        };
    }

    let lastHeroLogoKey = "";

    function resolveAirlineIcaoForLeg(focusLg, rot, selectedOfp, csStr) {
        let cand = String(
            (focusLg && focusLg.airline_icao) ||
            (rot && rot.airline_icao) ||
            (selectedOfp && selectedOfp.airline_icao) ||
            ""
        ).trim().toUpperCase().replace(/[^A-Z0-9]/g, "");
        if (cand.length >= 2 && cand.length <= 4) return cand;
        let m = String(csStr || "").trim().toUpperCase().match(/^([A-Z]{3})(?:\s|\d|$)/);
        return m ? m[1] : "";
    }

    function updateHeroAirlineLogo(alIcao, alIata) {
        let wrap = document.getElementById("active-leg-airline-logo-wrap");
        let img = document.getElementById("active-leg-airline-logo-img");
        let fb = document.getElementById("active-leg-airline-logo-fallback");
        if (!wrap || !img || !fb) return;

        let cleanIc = String(alIcao || "").trim().toUpperCase().replace(/[^A-Z0-9]/g, "");
        let cleanIa = String(alIata || "").trim().toUpperCase().replace(/[^A-Z0-9]/g, "");
        if (!cleanIc) {
            lastHeroLogoKey = "";
            wrap.className = "active-leg-logo-badge hidden";
            img.className = "active-leg-logo-img hidden";
            fb.className = "active-leg-logo-fallback hidden";
            return;
        }

        let key = cleanIc + "|" + cleanIa;
        if (key === lastHeroLogoKey && !wrap.classList.contains("hidden")) {
            return;
        }
        lastHeroLogoKey = key;

        wrap.className = "active-leg-logo-badge";
        fb.textContent = cleanIc;
        fb.className = "active-leg-logo-fallback";
        img.className = "active-leg-logo-img hidden";

        let baseApi = (typeof window.__scxApiBaseOverride === "string" && window.__scxApiBaseOverride)
            ? window.__scxApiBaseOverride
            : API_BASE;
        let url = baseApi + "/airline_logo/" + encodeURIComponent(cleanIc) + (cleanIa ? ("?iata=" + encodeURIComponent(cleanIa)) : "");

        img.onload = function () {
            if (lastHeroLogoKey !== key) return;
            img.className = "active-leg-logo-img";
            fb.className = "active-leg-logo-fallback hidden";
        };
        img.onerror = function () {
            if (lastHeroLogoKey !== key) return;
            img.className = "active-leg-logo-img hidden";
            fb.className = "active-leg-logo-fallback";
        };
        img.src = url;
    }

    let lastTelemetryParityRoot = null;
    let activePopoverClickKey = "";
    let activePopoverHoverKey = "";
    let currentPopoverContentMap = {
        dep_metar: { side: "dep", tag: "DEP METAR", tone: "blue", body: "METAR PENDING..." },
        arr_metar: { side: "arr", tag: "ARR METAR", tone: "blue", body: "METAR PENDING..." },
        dep_cat: null,
        arr_cat: null
    };

    function applyMetarPopoverUI() {
        let effKey = activePopoverHoverKey || activePopoverClickKey || "";
        let popEl = document.getElementById("active-leg-metar-popover");
        let tagEl = document.getElementById("active-leg-metar-pop-tag");
        let hintEl = document.getElementById("active-leg-metar-pop-hint");
        let bodyEl = document.getElementById("active-leg-metar-pop-body");

        let entry = effKey ? currentPopoverContentMap[effKey] : null;
        if (popEl && tagEl && bodyEl) {
            if (entry && entry.body) {
                let sideCls = (entry.side === "arr") ? "is-right" : "is-left";
                popEl.className = "metar-hover-popover " + sideCls;
                let tToneCls = entry.tone === "red" ? " is-red" : (entry.tone === "amber" ? " is-amber" : "");
                tagEl.className = "metar-pop-tag" + tToneCls;
                tagEl.textContent = sanitizeCoherentText(entry.tag || "METAR");
                if (hintEl) {
                    hintEl.textContent = (activePopoverClickKey && activePopoverClickKey === effKey) ? "PINNED - CLICK TO CLOSE" : "LIVE INFO";
                }
                let txt = sanitizeCoherentText(entry.body);
                let isMuted = (txt === "METAR PENDING..." || txt === "NO METAR AVAILABLE");
                bodyEl.className = isMuted ? "metar-pop-body is-muted" : "metar-pop-body";
                bodyEl.textContent = txt;
            } else {
                popEl.className = "metar-hover-popover hidden";
                bodyEl.textContent = "";
            }
        }

        let pillContainers = [
            document.getElementById("active-leg-dep-pills"),
            document.getElementById("active-leg-arr-pills")
        ];
        for (let ci = 0; ci < pillContainers.length; ci++) {
            let cont = pillContainers[ci];
            if (!cont || typeof cont.querySelectorAll !== "function") continue;
            let popEls = cont.querySelectorAll("[data-pop-key]");
            for (let wi = 0; wi < popEls.length; wi++) {
                let el = popEls[wi];
                let k = String(el.getAttribute("data-pop-key") || "");
                if (k && k === effKey) {
                    el.classList.add("is-highlighted");
                } else {
                    el.classList.remove("is-highlighted");
                }
            }
        }
    }

    function normalizePopoverKey(sideOrKey) {
        let s = String(sideOrKey || "").trim().toLowerCase();
        if (s === "dep") return "dep_metar";
        if (s === "arr") return "arr_metar";
        if (s === "dep_metar" || s === "arr_metar" || s === "dep_cat" || s === "arr_cat") return s;
        return "";
    }

    window.onMetarPillHover = function (sideOrKey, isEnter) {
        let cleanKey = normalizePopoverKey(sideOrKey);
        if (isEnter) {
            activePopoverHoverKey = cleanKey;
        } else if (activePopoverHoverKey === cleanKey) {
            activePopoverHoverKey = "";
        }
        applyMetarPopoverUI();
    };

    window.onToggleMetarHighlight = function (sideOrKey, e) {
        if (e && typeof e.stopPropagation === "function") e.stopPropagation();
        let cleanKey = normalizePopoverKey(sideOrKey);
        activePopoverClickKey = (activePopoverClickKey === cleanKey) ? "" : cleanKey;
        applyMetarPopoverUI();
    };

    window.onCloseMetarPopover = function (e) {
        if (e && typeof e.stopPropagation === "function") e.stopPropagation();
        activePopoverClickKey = "";
        activePopoverHoverKey = "";
        applyMetarPopoverUI();
    };

    function buildFlightPillStripHtml(pills, sideTag) {
        if (!Array.isArray(pills) || pills.length === 0) return "";
        let effKey = activePopoverHoverKey || activePopoverClickKey || "";
        let normSide = (sideTag === "dep" || sideTag === "arr") ? sideTag : "";
        // One row per category (WEATHER, DAY / NIGHT, APPROACH); pill tone colors are unchanged
        let buckets = { weather: "", light: "", approach: "" };
        for (let i = 0; i < pills.length; i++) {
            let html = "";
            let p = pills[i];
            if (!p || typeof p !== "object") continue;
            let kind = String(p.kind || "").toLowerCase();
            let rawLbl = sanitizeCoherentText(p.label || p.text || "").toUpperCase();
            if (!rawLbl) continue;
            if (kind === "solar" && rawLbl === "DAY") continue;
            let catKey = (kind === "solar") ? "light" : ((kind === "challenging") ? "approach" : "weather");

            let dispLbl = rawLbl;
            if (kind === "challenging") {
                // Enforce strict DEP vs ARR role safety in In-Game Panel too
                if (normSide === "dep" && (rawLbl.indexOf("TECH APP") >= 0 || rawLbl.indexOf("STEEP APP") >= 0 || rawLbl.indexOf("CAT B") === 0 || rawLbl.indexOf("CAT C") === 0 || rawLbl.indexOf("SHORT LDG") >= 0 || rawLbl.indexOf("HIGH ALT LDG") >= 0)) {
                    continue;
                }
                if (rawLbl.indexOf("CAT C") === 0) dispLbl = "CAT C BRIEF";
                else if (rawLbl.indexOf("CAT B") === 0) dispLbl = "CAT B / TECH APP";
            }

            let toneRaw = String(p.tone || "").toLowerCase();
            let toneCls = "tone-slate";
            if (toneRaw === "green" || toneRaw === "vfr") toneCls = "tone-green";
            else if (toneRaw === "blue" || toneRaw === "mvfr") toneCls = "tone-blue";
            else if (toneRaw === "indigo") toneCls = "tone-indigo";
            else if (toneRaw === "amber" || toneRaw === "caution") toneCls = "tone-amber";
            else if (toneRaw === "red" || toneRaw === "ifr" || toneRaw === "lifr") toneCls = "tone-red";
            else if (kind === "solar") toneCls = (dispLbl === "NIGHT") ? "tone-indigo" : "tone-amber";
            else if (kind === "challenging") toneCls = (dispLbl.indexOf("CAT C") === 0 || dispLbl === "STEEP APP") ? "tone-red" : "tone-amber";

            let rawTip = String(p.tooltip || (p.raw ? ("METAR " + p.raw) : "") || "").trim();
            let tipText = sanitizeCoherentText(
                kind === "challenging" && rawTip && rawTip.toUpperCase().indexOf(rawLbl) === -1
                    ? (rawLbl + " - " + rawTip)
                    : (rawTip || rawLbl)
            );
            let safeTip = escapeHtmlSafe(tipText);
            if (kind === "metar") {
                let wxSide = (p.side === "dep" || p.side === "arr") ? p.side : normSide;
                let popKey = wxSide ? (wxSide + "_metar") : "";
                let hiCls = (popKey && popKey === effKey) ? " is-highlighted" : "";
                let evAttrs = popKey
                    ? (' data-wx-side="' + wxSide + '" data-pop-key="' + popKey + '"' +
                        ' onmouseenter="window.onMetarPillHover && window.onMetarPillHover(\'' + popKey + '\', true)"' +
                        ' onmouseleave="window.onMetarPillHover && window.onMetarPillHover(\'' + popKey + '\', false)"' +
                        ' onclick="window.onToggleMetarHighlight && window.onToggleMetarHighlight(\'' + popKey + '\', event)"')
                    : '';
                html += '<span class="alh-pill is-wx-pill ' + toneCls + hiCls + '"' + evAttrs + '>' + escapeHtmlSafe(dispLbl) + '</span>';
            } else if (kind === "challenging" && normSide) {
                let popKey = normSide + "_cat_" + i;
                let hiCls = (popKey === effKey) ? " is-highlighted" : "";
                currentPopoverContentMap[popKey] = {
                    side: normSide,
                    tag: (normSide.toUpperCase() + " " + dispLbl),
                    tone: (toneCls === "tone-red") ? "red" : (toneCls === "tone-blue" ? "blue" : "amber"),
                    body: tipText
                };
                let evAttrs = ' data-pop-key="' + popKey + '"' +
                    ' onmouseenter="window.onMetarPillHover && window.onMetarPillHover(\'' + popKey + '\', true)"' +
                    ' onmouseleave="window.onMetarPillHover && window.onMetarPillHover(\'' + popKey + '\', false)"' +
                    ' onclick="window.onToggleMetarHighlight && window.onToggleMetarHighlight(\'' + popKey + '\', event)"';
                html += '<span class="alh-pill is-info-pill ' + toneCls + hiCls + '"' + evAttrs + '>' + escapeHtmlSafe(dispLbl) + '</span>';
            } else {
                html += '<span class="alh-pill ' + toneCls + '" title="' + safeTip + '" data-scx-tip="' + safeTip + '">' + escapeHtmlSafe(dispLbl) + '</span>';
            }
            buckets[catKey] += html;
        }
        let catDefs = [["weather", "WEATHER"], ["light", "DAY / NIGHT"], ["approach", "APPROACH"]];
        let out = "";
        for (let c = 0; c < catDefs.length; c++) {
            if (!buckets[catDefs[c][0]]) continue;
            out += '<div class="alh-pill-cat"><span class="alh-pill-cat-lbl">' + catDefs[c][1] + '</span><div class="alh-pill-cat-row">' + buckets[catDefs[c][0]] + '</div></div>';
        }
        return out;
    }

    function buildFallbackWeatherPillsFromLeg(wxObj, icao) {
        if (!wxObj || typeof wxObj !== "object") return [];
        let cat = String(wxObj.flight_cat || wxObj.category || "").trim().toUpperCase();
        if (!cat) return [];
        let wKt = (wxObj.wind_kt != null && isFinite(Number(wxObj.wind_kt))) ? Math.round(Number(wxObj.wind_kt)) : null;
        let gKt = (wxObj.gust_kt != null && isFinite(Number(wxObj.gust_kt))) ? Math.round(Number(wxObj.gust_kt)) : null;
        let metric = "";
        if (gKt != null && gKt > 0) metric = (wKt != null ? (wKt + "G" + gKt + "KT") : ("G" + gKt + "KT"));
        else if (wKt != null) metric = wKt + "KT";
        let lbl = metric ? (cat + " " + metric) : cat;
        let tone = "green";
        if (cat === "LIFR" || cat === "IFR") tone = "red";
        else if ((wKt != null && wKt >= 18) || (gKt != null && gKt >= 24)) tone = "amber";
        else if (cat === "MVFR") tone = "blue";
        let rawMetar = String(wxObj.raw_metar || "").trim();
        return [{
            kind: "metar",
            label: lbl,
            tone: tone,
            tooltip: rawMetar ? ("METAR " + rawMetar) : (String(icao || "") + " " + lbl)
        }];
    }

    function formatLegDurationShort(focusLg) {
        if (!focusLg || typeof focusLg !== "object") return "--";
        let rawStr = String(focusLg.planned_block_formatted || focusLg.duration_str || "").trim();
        if (rawStr) {
            let m = rawStr.match(/(\d+)\s*h\s*(\d{1,2})/i);
            if (m) return m[1] + "h" + (m[2].length < 2 ? ("0" + m[2]) : m[2]);
            return sanitizeCoherentText(rawStr.replace(/\s+/g, ""));
        }
        let dMin = Number(focusLg.planned_block_min || focusLg.duration_min || focusLg.scheduled_block_min || 0);
        if (dMin > 0) {
            let h = Math.floor(dMin / 60);
            let mn = Math.round(dMin % 60);
            return h > 0 ? (h + "h" + (mn < 10 ? ("0" + mn) : mn)) : (mn + "m");
        }
        return "--";
    }

    function formatLegDistanceNm(focusLg, selectedOfp) {
        let nm = 0;
        if (focusLg && focusLg.distance_nm != null) nm = Number(focusLg.distance_nm);
        else if (focusLg && focusLg.dist_nm != null) nm = Number(focusLg.dist_nm);
        else if (focusLg && focusLg.nm != null) nm = Number(focusLg.nm);
        else if (selectedOfp && selectedOfp.air_distance_nm != null) nm = Number(selectedOfp.air_distance_nm);
        else if (selectedOfp && selectedOfp.gc_distance_nm != null) nm = Number(selectedOfp.gc_distance_nm);
        if (isFinite(nm) && nm > 0) {
            return formatNumWithCommas(Math.round(nm)) + " NM";
        }
        return "";
    }

    function formatPtsMultiplierAscii(multVal) {
        let m = Number(multVal || 1);
        if (!isFinite(m) || m <= 1.001) return "";
        if (Math.abs(m * 10 - Math.round(m * 10)) < 0.01) {
            return "x" + m.toFixed(1);
        }
        return "x" + m.toFixed(2);
    }

    function updateDispatchRotationUI(rot, telemetryRoot) {
        if (telemetryRoot && typeof telemetryRoot === "object") {
            lastTelemetryParityRoot = telemetryRoot;
        }
        let tRoot = (telemetryRoot && typeof telemetryRoot === "object") ? telemetryRoot : lastTelemetryParityRoot;
        let secEl = document.getElementById("dispatch-rotation-section");
        let emptyEl = document.getElementById("flight-empty-state");
        if (!secEl) return;

        let hasRot = !!(rot && rot.has_rotation && Array.isArray(rot.legs) && rot.legs.length > 0);
        updateEfbTabStatusDots({ flightActive: hasRot });

        if (!hasRot) {
            lastDispatchRotPayload = null;
            userSelectedDispatchLegIdx = -1;
            lastObservedActiveFlightLegIdx = -1;
            lastAutoDispatchAnchorKey = "";
            let changedVis = false;
            if (!secEl.classList.contains("hidden")) {
                secEl.classList.add("hidden");
                changedVis = true;
            }
            if (emptyEl && emptyEl.classList.contains("hidden")) {
                emptyEl.classList.remove("hidden");
                changedVis = true;
            }
            if (changedVis) {
                lastDispatchRotSig = "hidden";
                lastDispatchStructuralKey = "0|0|0|0|0|0";
                notifyHeight(true);
                if (activeEfbTab === "flight") {
                    scheduleMsfsHeightFit("dispatchHidden");
                }
            }
            return;
        }
        if (emptyEl && !emptyEl.classList.contains("hidden")) {
            emptyEl.classList.add("hidden");
        }

        lastDispatchRotPayload = rot;
        let legs = rot.legs;
        let total = legs.length;
        let actIdx = (typeof rot.active_ofp_leg_index === "number") ? rot.active_ofp_leg_index : -1;
        let actFltIdx = (typeof rot.active_flight_leg_index === "number") ? rot.active_flight_leg_index : 0;
        if (actFltIdx < 0 || actFltIdx >= total) actFltIdx = 0;
        let genStatus = String(rot.generation_status || "idle");
        let genIdx = (typeof rot.generating_leg_index === "number") ? rot.generating_leg_index : -1;
        let genMsg = String(rot.generation_message || "");
        let simLive = !!(rot.sim_connected || rot.simconnect_connected);

        let dispSet = {};
        if (Array.isArray(rot.dispatched_legs)) {
            for (let d = 0; d < rot.dispatched_legs.length; d++) {
                dispSet[rot.dispatched_legs[d]] = true;
            }
        }

        let lpObj = (rot.live_punctuality && typeof rot.live_punctuality === "object") ? rot.live_punctuality : {};
        let curPhaseUp = String(lpObj.phase || (legs[actFltIdx] && legs[actFltIdx].phase) || "PREFLIGHT").toUpperCase();

        // AUTO-SELECT ACTIVE OPERATIONAL LEG ON TOTAL CHANGE, LEG ADVANCE, OR OOOI PHASE TRANSITION:
        // Clicking any leg pill inspects it in Tier 2; completing a leg automatically snaps to the new active leg!
        let autoKey = total + ":" + actFltIdx + ":" + curPhaseUp;
        if (autoKey !== lastAutoDispatchAnchorKey || (lastObservedActiveFlightLegIdx >= 0 && actFltIdx !== lastObservedActiveFlightLegIdx)) {
            lastAutoDispatchAnchorKey = autoKey;
            userSelectedDispatchLegIdx = -1;
        }
        lastObservedActiveFlightLegIdx = actFltIdx;

        let autoTargetIdx = actFltIdx;
        if (autoTargetIdx < 0 || autoTargetIdx >= total) {
            autoTargetIdx = (actIdx >= 0 && actIdx < total) ? actIdx : 0;
        }

        let targetIdx = (userSelectedDispatchLegIdx >= 0 && userSelectedDispatchLegIdx < total)
            ? userSelectedDispatchLegIdx
            : autoTargetIdx;
        currentDispatchNextTargetIdx = targetIdx;
        let isInspectingOtherLeg = (targetIdx !== actFltIdx);

        let selectedOfp = resolveSelectedLegOfpBriefing(rot, targetIdx);
        let ofpGenTs = selectedOfp ? String(selectedOfp.time_generated || 0) : "0";

        let hero = computeHeroCountdownModel(rot, legs, actFltIdx);
        let activeLegObj = legs[actFltIdx] || {};
        let activeLegOooi = activeLegObj.oooi || {};
        let legAlreadyStarted = (
            actFltIdx > 0 ||
            activeLegOooi.out_min != null || activeLegOooi.off_min != null ||
            activeLegOooi.on_min != null || activeLegOooi.in_min != null ||
            curPhaseUp === "TAXI_OUT" || curPhaseUp === "AIRBORNE" || curPhaseUp === "TAXI_IN" || curPhaseUp === "COMPLETED"
        );
        let simRateNow = Number(lpObj.sim_rate || 1.0);
        let simRateActive = !!lpObj.sim_rate_active || (Math.abs(simRateNow - 1.0) >= 0.1);
        let mismatchObj = (rot.clock_mismatch && typeof rot.clock_mismatch === "object") ? rot.clock_mismatch : {};
        let canSyncToSim = !!(
            !isInspectingOtherLeg &&
            mismatchObj.has_mismatch &&
            mismatchObj.can_sync_to_sim !== false &&
            rot.can_sync_to_sim !== false &&
            !legAlreadyStarted &&
            !simRateActive
        );
        let hasMismatch = canSyncToSim;
        let clockBadgeLbl = String(lpObj.clock_badge_label || "").trim();
        if (!clockBadgeLbl) {
            if (simRateActive) {
                let rTxt = (Math.abs(simRateNow - Math.round(simRateNow)) < 0.05) ? (Math.round(simRateNow) + "X") : (simRateNow.toFixed(1) + "X");
                clockBadgeLbl = "SIM UTC (" + rTxt + ")";
            } else if (legAlreadyStarted && simLive && String(rot.time_mode || "REAL").toUpperCase() === "REAL") {
                clockBadgeLbl = "SIM ZULU";
            } else {
                clockBadgeLbl = String(rot.time_mode || "REAL").toUpperCase() + " UTC";
            }
        }

        let isOnBreakNow = !!rot.on_break || String(lpObj.status || "").toUpperCase() === "ON_HOLD";
        let turnBetweenIdx = (typeof lpObj.turnaround_between_index === "number")
            ? lpObj.turnaround_between_index
            : ((actFltIdx > 0 && (curPhaseUp === "TURNAROUND" || isOnBreakNow)) ? (actFltIdx - 1) : -1);
        let remTurnLive = (typeof lpObj.remaining_turnaround_min === "number") ? Math.max(0, Math.round(lpObj.remaining_turnaround_min)) : null;
        let turnOverdueLive = (typeof lpObj.overdue_min === "number") ? Math.max(0, Math.round(lpObj.overdue_min)) : 0;

        // Resolve GSX Deboarding Notice strictly for Leg 2+ (NEVER for Leg 1 / targetIdx === 0!)
        let gsxGuard = null;
        if (targetIdx > 0) {
            if (rot.gsx_guard_by_leg && rot.gsx_guard_by_leg[String(targetIdx)]) {
                gsxGuard = rot.gsx_guard_by_leg[String(targetIdx)];
            } else if (rot.gsx_turnaround && rot.gsx_turnaround.deboarding_active === true) {
                gsxGuard = rot.gsx_turnaround;
            }
        }
        let isGsxDeboardingActive = Boolean(
            targetIdx > 0 &&
            gsxGuard &&
            (gsxGuard.deboarding_active === true || String(gsxGuard.status || "") === "DEBOARDING_IN_PROGRESS")
        );
        let gsxSig = isGsxDeboardingActive ? "DEBOARDING_IN_PROGRESS" : "none";

        let legPunctSig = "";
        for (let k = 0; k < total; k++) {
            let lgK = legs[k] || {};
            let pK = lgK.punctuality || {};
            let oK = lgK.oooi || {};
            let fK = lgK.foqa_result || null;
            let kStd = lgK.effective_std_hhmm || lgK.scheduled_std_hhmm || "";
            let kSta = lgK.effective_sta_hhmm || lgK.scheduled_sta_hhmm || "";
            let kBlk = lgK.planned_block_formatted || lgK.duration_str || "";
            legPunctSig += (oK.in_min != null ? "IN" : "") + (pK.status || "") + (pK.delta_min || 0) + kStd + kSta + kBlk + (lgK.dep_times_formatted || "") + (lgK.arr_times_formatted || "") + (fK && fK.leg_score != null ? ("F" + fK.leg_grade + Math.round(fK.leg_score)) : "") + ";";
        }
        let dutySum = (rot.duty_summary && typeof rot.duty_summary === "object") ? rot.duty_summary : null;
        let dutySig = dutySum ? (String(dutySum.duty_status || "") + ":" + String(dutySum.duty_score != null ? dutySum.duty_score : "") + ":" + String(dutySum.completed_legs || 0)) : "none";
        let lpLiveObj = (rot.live_punctuality && typeof rot.live_punctuality === "object") ? rot.live_punctuality : {};
        let paritySig = [
            String(rot.schedule_revision || 0),
            String(rot.dep_times_formatted || (tRoot && tRoot.dep_times_formatted) || ""),
            String(rot.arr_times_formatted || (tRoot && tRoot.arr_times_formatted) || ""),
            String(rot.planned_block_formatted || (tRoot && tRoot.planned_block_formatted) || ""),
            String(rot.effective_std_hhmm || (tRoot && tRoot.effective_std_hhmm) || ""),
            String(rot.effective_sta_hhmm || (tRoot && tRoot.effective_sta_hhmm) || ""),
            String(lpLiveObj.est_gate_hhmm || lpLiveObj.eta_hhmm || ""),
            String(rot.dep_metar_raw || (tRoot && tRoot.dep_metar_raw) || ""),
            String(rot.arr_metar_raw || (tRoot && tRoot.arr_metar_raw) || ""),
            String((rot.dep_wx_pill && rot.dep_wx_pill.text) || (tRoot && tRoot.dep_wx_pill && tRoot.dep_wx_pill.text) || ""),
            String((rot.arr_wx_pill && rot.arr_wx_pill.text) || (tRoot && tRoot.arr_wx_pill && tRoot.arr_wx_pill.text) || ""),
            String(Array.isArray(rot.dep_pills) ? rot.dep_pills.length : 0),
            String(Array.isArray(rot.arr_pills) ? rot.arr_pills.length : 0),
            String(rot.points_estimate && rot.points_estimate.total_pts ? rot.points_estimate.total_pts : 0),
            String(rot.last_completed_leg_debrief && rot.last_completed_leg_debrief.earned_pts ? rot.last_completed_leg_debrief.earned_pts : 0)
        ].join(",");

        let connPillsArr = Array.isArray(rot.connector_pills)
            ? rot.connector_pills
            : ((tRoot && Array.isArray(tRoot.connector_pills)) ? tRoot.connector_pills : []);
        let connSig = "";
        for (let ci = 0; ci < connPillsArr.length; ci++) {
            let cp = connPillsArr[ci] || {};
            connSig += String(cp.state || "") + ":" + String(cp.label || "") + ";";
        }
        let sig = [
            total, actIdx, actFltIdx, targetIdx, curPhaseUp, genStatus, genIdx, genMsg,
            rot.aircraft_name || "", rot.livery_registration || "", rot.time_mode || "", clockBadgeLbl,
            rot.total_rotation_str || "", rot.sim_clock_pending ? "1" : "0",
            isOnBreakNow ? "1" : "0", rot.can_hold ? "1" : "0", rot.can_resume ? "1" : "0",
            turnBetweenIdx, remTurnLive !== null ? remTurnLive : -1, turnOverdueLive, connSig,
            simLive ? "1" : "0", hero.heroText, hero.badgeText, hero.estLine,
            hasMismatch ? "1" : "0", gsxSig, legPunctSig, dutySig, paritySig, dismissedFoqaDebriefKey,
            ofpGenTs
        ].join("|");

        let wasHidden = secEl.classList.contains("hidden");
        if (wasHidden) {
            secEl.classList.remove("hidden");
        }

        // ====================================================================
        // TIER 1: FULL-WIDTH COMPACT ROTATION RIBBON (HIDDEN FOR 1-LEG FLIGHT)
        // ====================================================================
        let legsRow = document.getElementById("dispatch-rot-legs-row");
        if (legsRow) {
            if (total <= 1) {
                if (!legsRow.classList.contains("hidden")) {
                    legsRow.className = "rot-ribbon-row hidden";
                    legsRow.innerHTML = "";
                }
            } else if (sig !== lastDispatchRotSig || legsRow.classList.contains("hidden")) {
                let ribbonModeCls = (total >= 4) ? "is-quad-legs" : (total === 3 ? "is-triple-legs" : "is-dual-legs");
                legsRow.className = "rot-ribbon-row " + ribbonModeCls;

                let chipsHtml = "";
                let arrowHtml = (total >= 4) ? SCX_SVG_ARROW_XS : SCX_SVG_ARROW_SM;
                for (let i = 0; i < total; i++) {
                    let lg = legs[i] || {};
                    let isActLeg = (i === actFltIdx);
                    let isSel = (i === targetIdx);
                    let oooi = lg.oooi || {};
                    let pLg = lg.punctuality || {};
                    let isDone = Boolean(
                        (oooi.in_min !== null && oooi.in_min !== undefined)
                        || oooi.in_triggered === true
                        || String(oooi.phase || "").toUpperCase() === "COMPLETED"
                        || String(lg.status || "").toUpperCase() === "COMPLETED"
                    );
                    let hasTurnAfter = (i < total - 1);

                    // 3-State Flat Matte Hierarchy: BLUE = COMPLETED, GREEN = ACTIVE, SLATE GREY = FUTURE
                    let legStateName = isDone ? "completed" : (isActLeg ? "active" : "future");
                    let cls = "rot-ribbon-pill is-" + legStateName + "-leg";
                    if (isSel && isInspectingOtherLeg) {
                        cls += " is-inspected-leg";
                    }

                    let stdStr = lg.effective_std_hhmm || lg.scheduled_std_hhmm || lg.sched_dep_hhmm || "";
                    let staStr = lg.effective_sta_hhmm || lg.scheduled_sta_hhmm || "";
                    let statusCls = "rot-pill-status";
                    let statusHtml = "";
                    if (isDone) {
                        let dm = Number(pLg.delta_min || 0);
                        let dmLbl = (Math.abs(dm) <= 15) ? (total >= 4 ? "OK" : "ON TIME") : (dm > 0 ? ("+" + dm + "m") : (dm + "m"));
                        statusCls += (dm > 15) ? " is-done-delay" : (dm < -15 ? " is-done-early" : " is-done-ok");
                        let foqaLg = (lg.foqa_result && lg.foqa_result.leg_score != null) ? lg.foqa_result : null;
                        if (foqaLg) {
                            let gr = String(foqaLg.leg_grade || "B").toUpperCase();
                            let scInt = Math.round(Number(foqaLg.leg_score));
                            let grCls = "rot-pill-grade is-grade-" + gr.toLowerCase();
                            statusHtml = '<span class="' + grCls + '">' + escapeHtmlSafe(gr) + ' ' + scInt + '%</span>';
                        } else {
                            statusHtml = SCX_SVG_CHECK_SM + escapeHtmlSafe(dmLbl);
                        }
                    } else if (isActLeg && isOnBreakNow) {
                        statusCls += " is-paused";
                        statusHtml = "PAUSED";
                    } else if (isActLeg && (curPhaseUp === "AIRBORNE" || curPhaseUp === "TAXI_OUT" || curPhaseUp === "TAXI_IN")) {
                        statusCls += " is-live";
                        statusHtml = '<span class="rot-live-dot"></span>LIVE';
                    } else {
                        let upTxt = rot.sim_clock_pending ? "+30M" : (stdStr ? (stdStr + "Z") : "SCHED");
                        statusHtml = escapeHtmlSafe(upTxt);
                    }

                    let depSafe = escapeHtmlSafe(lg.dep_icao || "----");
                    let arrSafe = escapeHtmlSafe(lg.arr_icao || "----");
                    let windowTip = (stdStr && staStr) ? (stdStr + "Z - " + staStr + "Z") : (stdStr ? (stdStr + "Z") : "SCHEDULED");
                    let tip = "Leg " + (i + 1) + " (" + (lg.dep_icao || "") + " -> " + (lg.arr_icao || "") + ") | " + windowTip + " | Click to inspect or dispatch";

                    // Balanced 2-row card layout for ALL multi-leg strips (L1..L4):
                    // Row 1: L1 badge (left) + STD / FOQA grade / LIVE (right)
                    // Row 2: Vertically & horizontally centered large bold DEP -> ARR with neutral grey arrow
                    chipsHtml += '<button type="button" class="' + cls + '" data-leg-index="' + i + '" data-leg-state="' + legStateName + '" data-scx-tip="' + tip.replace(/"/g, "&quot;") + '" onclick="window.onSelectDispatchLegChip && window.onSelectDispatchLegChip(' + i + ', event)">' +
                        '<span class="rot-pill-compact-top">' +
                            '<span class="rot-pill-leg-num">L' + (i + 1) + '</span>' +
                            '<span class="' + statusCls + '">' + statusHtml + '</span>' +
                        '</span>' +
                        '<span class="rot-pill-route"><span>' + depSafe + '</span>' + arrowHtml + '<span>' + arrSafe + '</span></span>' +
                        '</button>';

                    if (hasTurnAfter) {
                        let nextLg = legs[i + 1] || {};
                        let turnM = Number(nextLg.turnaround_min || getActiveTurnaroundMin(rot));
                        let connObj = (connPillsArr && connPillsArr[i] && typeof connPillsArr[i] === "object") ? connPillsArr[i] : null;
                        let tCls = "rot-ribbon-turnaround";
                        let tLbl = turnM + "M";
                        let tTip = "Planned " + turnM + "m turnaround at " + (lg.arr_icao || "");

                        if (connObj) {
                            let cState = String(connObj.state || "future").toLowerCase();
                            tLbl = sanitizeCoherentText(connObj.label || (turnM + "M")).toUpperCase();
                            tTip = sanitizeCoherentText(connObj.tooltip || tTip);
                            if (cState === "hold") {
                                tCls += " is-hold-turnaround";
                            } else if (cState === "active" || cState === "due" || cState === "overdue") {
                                tCls += (cState === "overdue" || cState === "due") ? " is-active-turnaround is-due-turnaround" : " is-active-turnaround";
                            } else if (cState === "completed") {
                                tCls += " is-done-turnaround";
                            }
                        } else if (turnBetweenIdx === i) {
                            if (isOnBreakNow) {
                                tCls += " is-hold-turnaround";
                                tLbl = "PAUSED";
                                tTip = "Rotation paused at " + (lg.arr_icao || "");
                            } else if (turnOverdueLive > 0) {
                                tCls += " is-active-turnaround is-due-turnaround";
                                tLbl = "-" + turnOverdueLive + "M";
                                tTip = "Past scheduled departure by " + turnOverdueLive + "m at " + (lg.arr_icao || "");
                            } else {
                                let remShow = (remTurnLive !== null) ? remTurnLive : turnM;
                                tCls += " is-active-turnaround";
                                tLbl = (remShow === 0) ? "DUE" : (remShow + "M");
                                tTip = "Active turnaround at " + (lg.arr_icao || "") + " - " + remShow + "m remaining";
                            }
                        }

                        chipsHtml += '<div class="rot-ribbon-turnaround-wrap" data-scx-tip="' + tTip.replace(/"/g, "&quot;") + '">' +
                            '<span class="' + tCls + '" data-conn-index="' + i + '">' + escapeHtmlSafe(tLbl) + '</span>' +
                            '</div>';
                    }
                }
                legsRow.innerHTML = chipsHtml;
            }
        }

        // ====================================================================
        // TIER 2: PROMINENT SINGLE ACTIVE / INSPECTED LEG FOCUS CARD
        // ====================================================================
        let focusLg = legs[targetIdx] || legs[0] || {};
        let focusOooi = focusLg.oooi || {};
        let focusPunct = focusLg.punctuality || {};
        let focusDone = Boolean(
            (focusOooi.in_min !== null && focusOooi.in_min !== undefined)
            || focusOooi.in_triggered === true
            || String(focusOooi.phase || "").toUpperCase() === "COMPLETED"
            || String(focusLg.status || "").toUpperCase() === "COMPLETED"
        );
        let allLegsCompleted = Boolean(
            (dutySum && String(dutySum.duty_status || "").toUpperCase() === "COMPLETE")
            || (legs.length > 0 && legs.every(function (l) {
                let lo = (l && l.oooi) || {};
                return (lo.in_min !== null && lo.in_min !== undefined) || lo.in_triggered === true || String(lo.phase || "").toUpperCase() === "COMPLETED" || String((l && l.status) || "").toUpperCase() === "COMPLETED";
            }))
        );
        let isViewingCompletedLeg = focusDone;
        let isViewingFutureLeg = Boolean(!isViewingCompletedLeg && targetIdx > actFltIdx);
        let isViewingActiveLeg = Boolean(!isViewingCompletedLeg && !isViewingFutureLeg);
        let legViewMode = isViewingCompletedLeg ? "completed" : (isViewingFutureLeg ? "future" : "active");
        let focusDep = String(focusLg.dep_icao || "----").toUpperCase();
        let focusArr = String(focusLg.arr_icao || "----").toUpperCase();
        let focusStd = String(focusLg.effective_std_hhmm || focusLg.scheduled_std_hhmm || focusLg.sched_dep_hhmm || "");
        let focusSta = String(focusLg.effective_sta_hhmm || focusLg.scheduled_sta_hhmm || "");

        // Resolve display state for Tier 2 (active operational leg vs completed recap vs future preview)
        let cardStateCls = hero.stateClass;
        let cardPhaseText = hero.heroText;
        let cardBadgeCls = hero.stateClass;
        let cardBadgeText = hero.badgeText;
        let cardEstLine = hero.estLine;

        if (!isViewingActiveLeg) {
            cardStateCls = "is-inspected";
            if (isViewingCompletedLeg) {
                let fIn = focusOooi.in_hhmm || focusOooi.actual_in_zulu || focusPunct.eta_hhmm || "";
                let dm = Number(focusPunct.delta_min || 0);
                cardPhaseText = fIn ? ("LEG " + (targetIdx + 1) + " COMPLETED - IN " + fIn + "Z") : ("LEG " + (targetIdx + 1) + " COMPLETED");
                if (dm < -15) {
                    cardBadgeCls = "is-early";
                    cardBadgeText = "EARLY " + dm + "M";
                } else if (dm <= 15) {
                    cardBadgeCls = "is-on-time";
                    cardBadgeText = "ON TIME";
                } else if (dm > 30) {
                    cardBadgeCls = "is-severe-delay";
                    cardBadgeText = "DELAY +" + dm + "M";
                } else {
                    cardBadgeCls = "is-delay";
                    cardBadgeText = "DELAY +" + dm + "M";
                }
                cardEstLine = fIn ? ("IN " + fIn + "Z") : "COMPLETED";
            } else {
                cardPhaseText = focusStd ? ("SCHEDULED " + focusStd + "Z") : ("LEG " + (targetIdx + 1) + " SCHEDULED");
                cardBadgeCls = "is-inspected";
                cardBadgeText = "UPCOMING";
                let tTurn = Number(focusLg.turnaround_min || getActiveTurnaroundMin(rot));
                cardEstLine = (targetIdx > 0) ? ("TURNAROUND " + tTurn + "M") : (focusStd ? ("TARGET " + focusStd + "Z") : "SCHEDULED");
            }
        }

        let heroCardEl = document.getElementById("dispatch-vr-punct-strip");
        if (heroCardEl) {
            heroCardEl.className = "active-leg-hero-card " + cardStateCls;
        }

        let heroCdEl = document.getElementById("dispatch-hero-countdown");
        if (heroCdEl) {
            let safePhase = sanitizeCoherentText(cardPhaseText);
            if (isViewingActiveLeg && isOnBreakNow) {
                let pmStr = String(rot.pause_mode || (lpObj && lpObj.pause_mode) || "").toLowerCase();
                let modeSub = (pmStr === "full_sim") ? "SIM FROZEN" : ((pmStr === "save_end_duty") ? "DUTY SAVED" : "TIMER HELD");
                heroCdEl.innerHTML = '<span class="alh-cd-label">STATUS</span><span class="alh-cd-value">' + escapeHtmlSafe(modeSub) + '</span>';
            } else {
                let nmBadgeHtml = "";
                let corePhase = safePhase;
                let mNm = safePhase.match(/^(.+?)\s*\((\d+\s*NM)\)$/i);
                if (mNm) {
                    corePhase = mNm[1].trim();
                    nmBadgeHtml = '<span class="alh-phase-nm">' + escapeHtmlSafe(mNm[2].trim().toUpperCase()) + '</span>';
                }
                let mGate = corePhase.match(/^(GATE IN|PUSHBACK IN|TAXI TO GATE)\s+(.+)$/i);
                let mTurn = corePhase.match(/^TURNAROUND\s*[-:]?\s*(.+?)\s*(LEFT)?$/i);
                let mOver = corePhase.match(/^(PUSHBACK|TURNAROUND)\s+OVERDUE\s+(.+)$/i);
                let mSched = corePhase.match(/^(TARGET PUSHBACK|SCHEDULED)\s+(.+)$/i);
                if (mGate) {
                    heroCdEl.innerHTML = '<span class="alh-cd-label">' + escapeHtmlSafe(mGate[1].toUpperCase()) + '</span><span class="alh-cd-value">' + escapeHtmlSafe(mGate[2].replace(/[()]/g, "").trim().toUpperCase()) + '</span>' + nmBadgeHtml;
                } else if (mOver) {
                    heroCdEl.innerHTML = '<span class="alh-cd-label">' + escapeHtmlSafe(mOver[1].toUpperCase() + ' OVERDUE') + '</span><span class="alh-cd-value">' + escapeHtmlSafe(mOver[2].trim().toUpperCase()) + '</span>' + nmBadgeHtml;
                } else if (mTurn) {
                    heroCdEl.innerHTML = '<span class="alh-cd-label">TURNAROUND</span><span class="alh-cd-value">' + escapeHtmlSafe(mTurn[1].trim().toUpperCase()) + '</span>' + nmBadgeHtml;
                } else if (mSched) {
                    heroCdEl.innerHTML = '<span class="alh-cd-label">' + escapeHtmlSafe(mSched[1].toUpperCase()) + '</span><span class="alh-cd-value">' + escapeHtmlSafe(mSched[2].trim().toUpperCase()) + '</span>' + nmBadgeHtml;
                } else {
                    heroCdEl.innerHTML = '<span class="alh-cd-value">' + escapeHtmlSafe(corePhase.toUpperCase()) + '</span>' + nmBadgeHtml;
                }
            }
        }

        let clkPillEl = document.getElementById("dispatch-vr-clock-mode");
        if (clkPillEl) {
            if (!isViewingActiveLeg) {
                clkPillEl.className = "dispatch-vr-clock-pill hidden";
            } else {
                clkPillEl.textContent = sanitizeCoherentText(clockBadgeLbl);
                if (canSyncToSim) {
                    clkPillEl.className = "dispatch-vr-clock-pill is-mismatch";
                } else if (simRateActive) {
                    clkPillEl.className = "dispatch-vr-clock-pill is-sim-rate";
                } else {
                    clkPillEl.className = "dispatch-vr-clock-pill";
                }
            }
        }

        let srPillEl = document.getElementById("dispatch-vr-simrate-badge");
        if (srPillEl) {
            let liveP = (rot && rot.live_punctuality && typeof rot.live_punctuality === "object") ? rot.live_punctuality : null;
            let actSrVal = Number((liveP && liveP.active_sim_rate) || (rot && rot.active_sim_rate) || (tRoot && tRoot.active_sim_rate) || 1);
            if (isViewingActiveLeg && !isOnBreakNow && actSrVal >= 2) {
                let isX4 = actSrVal >= 4;
                srPillEl.textContent = isX4 ? "SIM x4" : "SIM x2";
                srPillEl.className = isX4 ? "dispatch-vr-simrate-badge is-x4" : "dispatch-vr-simrate-badge";
            } else {
                srPillEl.className = "dispatch-vr-simrate-badge hidden";
            }
        }

        let syncBtnEl = document.getElementById("dispatch-vr-sync-sim-btn");
        if (syncBtnEl) {
            if (isViewingActiveLeg && canSyncToSim) {
                syncBtnEl.className = "dispatch-vr-sync-btn";
                syncBtnEl.setAttribute("data-scx-tip", sanitizeCoherentText(mismatchObj.message || "Sim clock mismatch") + " - Click to sync rotation to MSFS SimConnect Zulu (+30m)");
            } else {
                syncBtnEl.className = "dispatch-vr-sync-btn hidden";
            }
        }
        let setClockBtnEl = document.getElementById("dispatch-vr-set-sim-clock-btn");
        if (setClockBtnEl) {
            if (isViewingActiveLeg && canSyncToSim && mismatchObj.can_set_sim_clock) {
                let isRealMode = String(rot.time_mode || "REAL").toUpperCase() === "REAL";
                setClockBtnEl.className = "dispatch-vr-sync-btn";
                if (!isSetSimClockInFlight) setClockBtnEl.textContent = isRealMode ? "MSFS TO REAL UTC" : "SET MSFS CLOCK";
                setClockBtnEl.setAttribute("data-scx-tip", isRealMode
                    ? "Set the MSFS clock to the real UTC so the sim and the schedule agree"
                    : "Set the MSFS clock to the boarding window of the custom STD");
            } else {
                setClockBtnEl.className = "dispatch-vr-sync-btn hidden";
            }
        }

        let canReadyNow = isViewingActiveLeg && (rot.can_ready_now !== false) && !rot.sim_clock_pending && !isOnBreakNow;
        let readyBtnEl = document.getElementById("dispatch-vr-ready-now-btn");
        if (readyBtnEl) {
            let nextReadyCls = canReadyNow ? "dispatch-vr-ready-btn" : "dispatch-vr-ready-btn hidden";
            if (readyBtnEl.className !== nextReadyCls) readyBtnEl.className = nextReadyCls;
        }
        let pauseBtnEl = document.getElementById("dispatch-vr-pause-btn");
        if (pauseBtnEl) {
            let canPauseNow = isViewingActiveLeg && !rot.sim_clock_pending && !isOnBreakNow && (rot.can_pause !== false);
            let canResumeNow = isViewingActiveLeg && isOnBreakNow && (rot.can_resume !== false);
            let showPauseBtn = Boolean(canPauseNow || canResumeNow);
            if (!showPauseBtn) {
                if (pauseBtnEl.className !== "dispatch-vr-pause-btn hidden") {
                    pauseBtnEl.className = "dispatch-vr-pause-btn hidden";
                }
            } else if (canResumeNow) {
                if (pauseBtnEl.className !== "dispatch-vr-pause-btn is-paused") {
                    pauseBtnEl.className = "dispatch-vr-pause-btn is-paused";
                }
                if (!isPauseActionInFlight && pauseBtnEl.textContent !== "RESUME") {
                    pauseBtnEl.textContent = "RESUME";
                }
            } else {
                if (pauseBtnEl.className !== "dispatch-vr-pause-btn") {
                    pauseBtnEl.className = "dispatch-vr-pause-btn";
                }
                if (!isPauseActionInFlight && pauseBtnEl.textContent !== "PAUSE") {
                    pauseBtnEl.textContent = "PAUSE";
                }
            }
        }

        let backActiveBtnEl = document.getElementById("dispatch-vr-back-active-btn");
        if (backActiveBtnEl) {
            if (!isViewingActiveLeg && !allLegsCompleted) {
                backActiveBtnEl.className = "dispatch-vr-back-btn";
                backActiveBtnEl.textContent = "BACK TO ACTIVE LEG (L" + (actFltIdx + 1) + ")";
            } else {
                backActiveBtnEl.className = "dispatch-vr-back-btn hidden";
            }
        }

        let punctBadgeEl = document.getElementById("dispatch-vr-punct-badge");
        if (punctBadgeEl) {
            punctBadgeEl.className = "dispatch-vr-punct-badge " + cardBadgeCls;
            punctBadgeEl.textContent = sanitizeCoherentText(cardBadgeText);
        }

        // Row 1 Left: Leg Badge ("LEG 2/4" borderless emerald pill, moved out of ICAO column)
        let legBadgeEl = document.getElementById("active-leg-badge");
        if (legBadgeEl) {
            legBadgeEl.textContent = "LEG " + (targetIdx + 1) + "/" + Math.max(1, total);
            let legBadgeMod = focusDone ? " is-completed" : (isInspectingOtherLeg ? " is-inspected" : "");
            legBadgeEl.className = "active-leg-badge" + legBadgeMod;
        }

        // Row 2: Hero Airline & Aircraft Identity Header (Prominent Logo + Callsign/Airline | Aircraft + Reg Pill)
        let csStr = String(focusLg.callsign || (selectedOfp && (selectedOfp.display_flight || selectedOfp.callsign)) || "").trim();
        let alNameStr = String(focusLg.airline_name || rot.airline_name || (selectedOfp && selectedOfp.airline_name) || "").trim();
        let acStr = String(rot.aircraft_name || (selectedOfp && (selectedOfp.aircraft_name || selectedOfp.aircraft_icao)) || rot.icao_type || "").trim();
        let regStr = String(rot.livery_registration || (selectedOfp && selectedOfp.registration) || "").trim().toUpperCase();
        let heroAlIcao = resolveAirlineIcaoForLeg(focusLg, rot, selectedOfp, csStr);
        let heroAlIata = String((focusLg && focusLg.airline_iata) || (rot && rot.airline_iata) || "").trim().toUpperCase();
        updateHeroAirlineLogo(heroAlIcao, heroAlIata);

        let csEl = document.getElementById("active-leg-callsign");
        if (csEl) {
            csEl.textContent = sanitizeCoherentText(csStr || ("LEG " + (targetIdx + 1) + " OF " + Math.max(1, total)));
        }
        let alNameEl = document.getElementById("active-leg-airline-name");
        if (alNameEl) {
            let showAlName = Boolean(alNameStr && alNameStr.toUpperCase() !== csStr.toUpperCase());
            if (showAlName) {
                alNameEl.textContent = sanitizeCoherentText(alNameStr);
                alNameEl.className = "alh-airline-name";
            } else {
                alNameEl.textContent = "";
                alNameEl.className = "alh-airline-name hidden";
            }
        }
        let acModelEl = document.getElementById("active-leg-aircraft-model");
        if (acModelEl) {
            if (acStr) {
                acModelEl.textContent = sanitizeCoherentText(acStr);
                acModelEl.className = "alh-aircraft-model";
            } else {
                acModelEl.textContent = "";
                acModelEl.className = "alh-aircraft-model hidden";
            }
        }
        let regPillEl = document.getElementById("active-leg-reg-pill");
        if (regPillEl) {
            if (regStr) {
                regPillEl.textContent = sanitizeCoherentText(regStr);
                regPillEl.className = "alh-reg-pill";
            } else {
                regPillEl.textContent = "";
                regPillEl.className = "alh-reg-pill hidden";
            }
        }

        // Row 3: Desktop-Parity 3-Column Route Stage (DEP | Center Track + EST PTS | ARR)
        let depIcaoEl = document.getElementById("active-leg-dep-icao");
        if (depIcaoEl) depIcaoEl.textContent = focusDep;
        let arrIcaoEl = document.getElementById("active-leg-arr-icao");
        if (arrIcaoEl) arrIcaoEl.textContent = focusArr;

        // Unified Zulu / Local Schedule Times (or Actual OUT / IN on Completed Leg Recap)
        let depTimeStr = "";
        let arrTimeStr = "";
        if (isViewingCompletedLeg) {
            depTimeStr = String(focusLg.dep_times_formatted || (focusStd ? (focusStd + "Z") : "--:--Z")).trim();
            arrTimeStr = String(focusLg.arr_times_formatted || (focusSta ? (focusSta + "Z") : "--:--Z")).trim();
        } else if (isViewingActiveLeg) {
            depTimeStr = String(rot.dep_times_formatted || (tRoot && tRoot.dep_times_formatted) || "").trim();
            arrTimeStr = String(rot.arr_times_formatted || (tRoot && tRoot.arr_times_formatted) || "").trim();
        } else {
            depTimeStr = String(focusLg.dep_times_formatted || "").trim();
            arrTimeStr = String(focusLg.arr_times_formatted || "").trim();
        }
        if (!depTimeStr) {
            depTimeStr = (rot.sim_clock_pending && !focusStd) ? "SIM +30M" : (focusStd ? (focusStd + "Z") : "--:--Z");
        }
        if (!arrTimeStr) {
            arrTimeStr = (rot.sim_clock_pending && !focusSta) ? "AUTO" : (focusSta ? (focusSta + "Z") : "--:--Z");
        }
        let depTimeEl = document.getElementById("active-leg-dep-time");
        if (depTimeEl) depTimeEl.textContent = sanitizeCoherentText(depTimeStr);
        let arrTimeEl = document.getElementById("active-leg-arr-time");
        if (arrTimeEl) arrTimeEl.textContent = sanitizeCoherentText(arrTimeStr);

        // Estimated / actual row under each airport (active leg: EST or ACT live, completed leg: ACT, future leg: none)
        let estDepHhmm = "";
        let estArrHhmm = "";
        let estDepLbl = "EST";
        let estArrLbl = "EST";
        if (isViewingCompletedLeg) {
            estDepHhmm = String(focusOooi.out_hhmm || focusOooi.actual_out_zulu || "").trim();
            estArrHhmm = String(focusOooi.in_hhmm || focusOooi.actual_in_zulu || "").trim();
            estDepLbl = "ACT";
            estArrLbl = "ACT";
        } else if (isViewingActiveLeg && !rot.sim_clock_pending) {
            estDepHhmm = String(hero.estDepOut || "");
            estArrHhmm = String(hero.estArrOut || "");
            estDepLbl = hero.estDepIsActual ? "ACT" : "EST";
            estArrLbl = hero.estArrIsActual ? "ACT" : "EST";
        }
        setRouteEstRow("dep", estDepLbl, estDepHhmm, focusStd, zuluLocalOffsetJs(depTimeStr));
        setRouteEstRow("arr", estArrLbl, estArrHhmm, focusSta, zuluLocalOffsetJs(arrTimeStr));

        // Dedicated DEP (Left) & ARR (Right) Borderless Opaque Pill Strips (METAR + Solar + Cat B/C)
        let depMetarRaw = sanitizeCoherentText(
            !isInspectingOtherLeg
                ? (rot.dep_metar_raw || (tRoot && tRoot.dep_metar_raw) || focusLg.dep_metar_raw || "")
                : (focusLg.dep_metar_raw || (focusLg.dep_weather && focusLg.dep_weather.raw_metar) || "")
        );
        let arrMetarRaw = sanitizeCoherentText(
            !isInspectingOtherLeg
                ? (rot.arr_metar_raw || (tRoot && tRoot.arr_metar_raw) || focusLg.arr_metar_raw || "")
                : (focusLg.arr_metar_raw || (focusLg.weather && focusLg.weather.raw_metar) || "")
        );
        let depWxPillObj = !isInspectingOtherLeg
            ? (rot.dep_wx_pill || (tRoot && tRoot.dep_wx_pill) || focusLg.dep_wx_pill || null)
            : (focusLg.dep_wx_pill || null);
        let arrWxPillObj = !isInspectingOtherLeg
            ? (rot.arr_wx_pill || (tRoot && tRoot.arr_wx_pill) || focusLg.arr_wx_pill || null)
            : (focusLg.arr_wx_pill || null);

        // Populate floating hover/click METAR popover backing store (ZERO fixed layout lines!)
        currentPopoverContentMap.dep_cat = null;
        currentPopoverContentMap.arr_cat = null;
        currentPopoverContentMap.dep_metar = {
            side: "dep",
            tag: ("DEP METAR " + focusDep).trim(),
            tone: "blue",
            body: depMetarRaw || "METAR PENDING..."
        };
        currentPopoverContentMap.arr_metar = {
            side: "arr",
            tag: ("ARR METAR " + focusArr).trim(),
            tone: "blue",
            body: arrMetarRaw || "METAR PENDING..."
        };

        let depPillsArr = !isInspectingOtherLeg
            ? (Array.isArray(rot.dep_pills) ? rot.dep_pills.slice() : (tRoot && Array.isArray(tRoot.dep_pills) ? tRoot.dep_pills.slice() : []))
            : (Array.isArray(focusLg.dep_pills) ? focusLg.dep_pills.slice() : buildFallbackWeatherPillsFromLeg(focusLg.dep_weather, focusDep));
        let arrPillsArr = !isInspectingOtherLeg
            ? (Array.isArray(rot.arr_pills) ? rot.arr_pills.slice() : (tRoot && Array.isArray(tRoot.arr_pills) ? tRoot.arr_pills.slice() : []))
            : (Array.isArray(focusLg.arr_pills) ? focusLg.arr_pills.slice() : buildFallbackWeatherPillsFromLeg(focusLg.weather, focusArr));

        // Ensure dep_wx_pill / arr_wx_pill are always present first if backend supplied them directly
        if (depWxPillObj && depWxPillObj.text && !depPillsArr.some(function (x) { return x && String(x.kind || "").toLowerCase() === "metar"; })) {
            depPillsArr.unshift({ kind: "metar", side: "dep", icao: focusDep, label: depWxPillObj.text, tone: depWxPillObj.tone || "vfr", raw: depMetarRaw, tooltip: depMetarRaw ? ("METAR " + depMetarRaw) : depWxPillObj.text });
        }
        if (arrWxPillObj && arrWxPillObj.text && !arrPillsArr.some(function (x) { return x && String(x.kind || "").toLowerCase() === "metar"; })) {
            arrPillsArr.unshift({ kind: "metar", side: "arr", icao: focusArr, label: arrWxPillObj.text, tone: arrWxPillObj.tone || "vfr", raw: arrMetarRaw, tooltip: arrMetarRaw ? ("METAR " + arrMetarRaw) : arrWxPillObj.text });
        }

        let depPillsHtml = buildFlightPillStripHtml(depPillsArr, "dep");
        let arrPillsHtml = buildFlightPillStripHtml(arrPillsArr, "arr");
        let hasDepPillsNow = !!depPillsHtml;
        let hasArrPillsNow = !!arrPillsHtml;

        let depPillsEl = document.getElementById("active-leg-dep-pills");
        if (depPillsEl) {
            if (hasDepPillsNow) {
                depPillsEl.className = "alh-pills-row is-left";
                depPillsEl.innerHTML = depPillsHtml;
            } else {
                depPillsEl.className = "alh-pills-row is-left hidden";
                depPillsEl.innerHTML = "";
            }
        }
        let arrPillsEl = document.getElementById("active-leg-arr-pills");
        if (arrPillsEl) {
            if (hasArrPillsNow) {
                arrPillsEl.className = "alh-pills-row is-right";
                arrPillsEl.innerHTML = arrPillsHtml;
            } else {
                arrPillsEl.className = "alh-pills-row is-right hidden";
                arrPillsEl.innerHTML = "";
            }
        }
        applyMetarPopoverUI();

        // Center Duration & Distance (clean margin spacing, ZERO middle-dot)
        let durShort = formatLegDurationShort(focusLg);
        let distNmStr = formatLegDistanceNm(focusLg, selectedOfp);
        let durEl = document.getElementById("active-leg-dur");
        let distEl = document.getElementById("active-leg-dist");
        if (durEl) {
            durEl.textContent = durShort;
            durEl.className = distNmStr ? "alh-meta-dur has-dist" : "alh-meta-dur";
        }
        if (distEl) {
            if (distNmStr) {
                distEl.textContent = distNmStr;
                distEl.className = "alh-meta-dist";
            } else {
                distEl.textContent = "";
                distEl.className = "alh-meta-dist hidden";
            }
        }

        // Physically Accurate Airplane Progress Track (0% Pre-Departure Left -> 2%..98% Airborne -> 98% Arrived/Done)
        let rawProgPct = (tRoot && tRoot.leg_progress_pct != null)
            ? Number(tRoot.leg_progress_pct)
            : (rot.leg_progress_pct != null ? Number(rot.leg_progress_pct) : 0);
        let isLegArrivedTaxiIn = (
            !isInspectingOtherLeg &&
            !focusDone &&
            (curPhaseUp === "TAXI_IN" || focusOooi.on_min != null)
        );
        let isLegAirborneLive = (
            !isInspectingOtherLeg &&
            !focusDone &&
            !isLegArrivedTaxiIn &&
            (curPhaseUp === "AIRBORNE" || (focusOooi.off_min != null && focusOooi.on_min == null))
        );
        let centerMetaEl = document.getElementById("active-leg-center-meta");
        let trackWrapEl = document.getElementById("active-leg-track-wrap");
        let trackLeftEl = document.getElementById("active-leg-track-left");
        let trackPlaneEl = document.getElementById("active-leg-track-plane");
        let completedLblEl = document.getElementById("active-leg-completed-lbl");
        if (centerMetaEl) {
            centerMetaEl.className = focusDone ? "alh-center-meta is-completed" : "alh-center-meta";
        }
        if (completedLblEl) {
            completedLblEl.className = focusDone ? "alh-completed-lbl" : "alh-completed-lbl hidden";
            completedLblEl.style.display = focusDone ? "" : "none";
        }
        if (trackWrapEl) {
            if (focusDone) {
                // Completed legs: completely hide horizontal track line AND airplane icon!
                trackWrapEl.className = "alh-track-wrap hidden";
                trackWrapEl.style.display = "none";
                if (trackPlaneEl) trackPlaneEl.style.display = "none";
            } else {
                trackWrapEl.className = "alh-track-wrap";
                trackWrapEl.style.display = "";
                if (trackPlaneEl) trackPlaneEl.style.display = "";
            }
        }
        if (!focusDone && trackLeftEl && trackPlaneEl) {
            if (isLegArrivedTaxiIn) {
                trackLeftEl.className = "alh-track-left is-live";
                trackLeftEl.style.width = "100%";
                trackPlaneEl.className = "alh-track-plane is-arrived-live";
                trackPlaneEl.style.left = "98%";
            } else if (isLegAirborneLive) {
                let pctClamped = Math.max(2, Math.min(98, isFinite(rawProgPct) ? rawProgPct : 2));
                let pctCss = pctClamped.toFixed(1) + "%";
                trackLeftEl.className = "alh-track-left is-live";
                trackLeftEl.style.width = pctCss;
                trackPlaneEl.className = "alh-track-plane is-live";
                trackPlaneEl.style.left = pctCss;
            } else {
                // Pre-Departure (STANDBY / PREFLIGHT / TURNAROUND / HOLD / TAXI_OUT before OFF): parked at left start (0% fill)
                trackLeftEl.className = "alh-track-left";
                trackLeftEl.style.width = "0%";
                trackPlaneEl.className = "alh-track-plane is-predep";
                trackPlaneEl.style.left = "2%";
            }
        }

        // Center Borderless Opaque Estimated Points Pill (EST. +X,XXX PTS  x2.0)
        let ptsEst = (rot.points_estimate && typeof rot.points_estimate === "object")
            ? rot.points_estimate
            : ((tRoot && tRoot.points_estimate && typeof tRoot.points_estimate === "object") ? tRoot.points_estimate : null);
        let ptsPillEl = document.getElementById("active-leg-pts-pill");
        let hasPtsPillNow = false;
        if (ptsPillEl) {
            let estTotal = ptsEst ? Math.round(Number(ptsEst.total_pts || 0)) : 0;
            if (estTotal > 0 && !isViewingCompletedLeg) {
                let estLegsCnt = Number(ptsEst.legs_count || total || 1);
                let multAscii = (estLegsCnt > 1) ? formatPtsMultiplierAscii(ptsEst.multiplier) : "";
                let ptsHtml = '<span>EST. +' + formatNumWithCommas(estTotal) + ' PTS</span>' +
                    (multAscii ? ('<span class="alh-pts-mult">' + escapeHtmlSafe(multAscii) + '</span>') : '');
                let bdRows = Array.isArray(ptsEst.breakdown) ? ptsEst.breakdown : [];
                let bdParts = [];
                for (let bi = 0; bi < bdRows.length; bi++) {
                    let br = bdRows[bi];
                    if (br && br.label && Number(br.pts) > 0) {
                        bdParts.push(sanitizeCoherentText(br.label) + " +" + Math.round(Number(br.pts)));
                    }
                }
                let ptsTip = bdParts.length > 0
                    ? ("Estimated Flight Points: " + bdParts.join(" / "))
                    : sanitizeCoherentText(ptsEst.summary_label || ("EST. +" + formatNumWithCommas(estTotal) + " PTS"));
                ptsPillEl.className = "alh-pts-pill";
                ptsPillEl.style.display = "";
                ptsPillEl.innerHTML = ptsHtml;
                ptsPillEl.setAttribute("title", ptsTip);
                ptsPillEl.setAttribute("data-scx-tip", ptsTip);
                hasPtsPillNow = true;
            } else {
                ptsPillEl.className = "alh-pts-pill hidden";
                ptsPillEl.style.display = "none";
                ptsPillEl.innerHTML = "";
                ptsPillEl.removeAttribute("title");
                ptsPillEl.removeAttribute("data-scx-tip");
            }
        }

        // 2B. STRICT PER-LEG ARCHIVED FOQA RECAP CARD (ONLY ON COMPLETED LEGS OR FULL ROTATION COMPLETE — ZERO LEAK ON ACTIVE OR FUTURE LEGS!)
        let foqaBarEl = document.getElementById("dispatch-foqa-debrief-bar");
        let isFoqaDebriefVisible = false;
        if (foqaBarEl) {
            let isInFlightBusy = (curPhaseUp === "AIRBORNE" || curPhaseUp === "TAXI_OUT" || curPhaseUp === "TAXI_IN");
            let lastDebriefObj = (rot.last_completed_leg_debrief && typeof rot.last_completed_leg_debrief === "object")
                ? rot.last_completed_leg_debrief
                : ((tRoot && tRoot.last_completed_leg_debrief && typeof tRoot.last_completed_leg_debrief === "object") ? tRoot.last_completed_leg_debrief : null);
            let sameRotDebrief = (lastDebriefObj && (!rot.rotation_id || !lastDebriefObj.rotation_id || String(lastDebriefObj.rotation_id) === String(rot.rotation_id)))
                ? lastDebriefObj
                : null;
            let effDutySum = (dutySum && String(dutySum.duty_status || "").toUpperCase() === "COMPLETE")
                ? dutySum
                : ((sameRotDebrief && sameRotDebrief.duty_summary && String(sameRotDebrief.duty_summary.duty_status || "").toUpperCase() === "COMPLETE") ? sameRotDebrief.duty_summary : null);
            let showDutyComplete = Boolean(effDutySum && allLegsCompleted && !isInFlightBusy && targetIdx === total - 1);
            let newlyUnlockedArr = (sameRotDebrief && Array.isArray(sameRotDebrief.newly_unlocked_badges))
                ? sameRotDebrief.newly_unlocked_badges
                : [];
            let badgePillHtml = "";
            if (newlyUnlockedArr.length > 0 && newlyUnlockedArr[0] && newlyUnlockedArr[0].title) {
                let bTitle = sanitizeCoherentText(String(newlyUnlockedArr[0].title).toUpperCase());
                let extraSuffix = newlyUnlockedArr.length > 1 ? (" +" + (newlyUnlockedArr.length - 1)) : "";
                badgePillHtml = '<span class="foqa-rank-pill">' + escapeHtmlSafe("BADGE " + bTitle + extraSuffix) + '</span>';
            }

            // Strictly resolve ONLY THIS inspected completed leg's archived FOQA debrief!
            let debriefRes = null;
            let debriefPtsVal = 0;
            if (isViewingCompletedLeg && !showDutyComplete) {
                let byLegDebrief = (rot.foqa_debrief_by_leg && typeof rot.foqa_debrief_by_leg === "object")
                    ? rot.foqa_debrief_by_leg[String(targetIdx)]
                    : null;
                debriefRes = focusLg.foqa_result
                    || (byLegDebrief && byLegDebrief.foqa_result)
                    || (sameRotDebrief && Number(sameRotDebrief.leg_index) === targetIdx ? sameRotDebrief.foqa_result : null)
                    || null;
                debriefPtsVal = Number(
                    (focusLg.points_result && focusLg.points_result.earned_pts)
                    || (byLegDebrief && (byLegDebrief.earned_pts || byLegDebrief.leg_earned_pts))
                    || (debriefRes && (debriefRes.earned_pts || debriefRes.leg_earned_pts))
                    || (sameRotDebrief && Number(sameRotDebrief.leg_index) === targetIdx ? (sameRotDebrief.earned_pts || sameRotDebrief.leg_earned_pts) : 0)
                    || 0
                );
            }

            if (showDutyComplete) {
                let dGrade = String(effDutySum.duty_grade || "A").toUpperCase();
                let dScore = (effDutySum.duty_score != null) ? Math.round(Number(effDutySum.duty_score)) : null;
                let dPlanned = Number(effDutySum.planned_legs || total || 1);
                let lastLg = legs[total - 1] || {};
                let lastFoqa = (sameRotDebrief && sameRotDebrief.foqa_result) || lastLg.foqa_result || null;

                let metricsHtml = "";
                if (lastFoqa && lastFoqa.touchdown_fpm != null) {
                    metricsHtml += '<span class="foqa-metric-item">' + Math.round(Number(lastFoqa.touchdown_fpm)) + ' FPM</span>';
                }
                if (lastFoqa && lastFoqa.runway_geometry_available && lastFoqa.centerline_m != null) {
                    metricsHtml += '<span class="foqa-metric-item is-muted">' + Number(lastFoqa.centerline_m).toFixed(1) + 'M CL</span>';
                }

                let rotPtsTotal = Number(
                    (sameRotDebrief && (sameRotDebrief.rotation_total_points || sameRotDebrief.earned_pts)) ||
                    (lastLg.points_result && (lastLg.points_result.rotation_total_points || lastLg.points_result.earned_pts)) ||
                    0
                );
                let rotMult = dPlanned >= 4 ? 1.30 : (dPlanned === 3 ? 1.20 : (dPlanned === 2 ? 1.10 : 1.0));
                let multAscii = (dPlanned > 1) ? formatPtsMultiplierAscii(rotMult) : "";
                let ptsPillHtml = rotPtsTotal > 0
                    ? ('<span class="foqa-pts-pill">+' + formatNumWithCommas(Math.round(rotPtsTotal)) + ' PTS' +
                        (multAscii ? ('<span class="foqa-pts-mult">' + escapeHtmlSafe(multAscii) + '</span>') : '') +
                        '</span>')
                    : '';

                let legPartsHtml = "";
                for (let li = 0; li < total; li++) {
                    let lr = legs[li] && legs[li].foqa_result;
                    if (lr && lr.leg_score != null) {
                        legPartsHtml += '<span class="foqa-sub-item">L' + (li + 1) + ' ' + Math.round(Number(lr.leg_score)) + '%</span>';
                    }
                }
                if (effDutySum.avg_cabin_score != null) {
                    legPartsHtml += '<span class="foqa-sub-item">CABIN ' + Math.round(Number(effDutySum.avg_cabin_score)) + '%</span>';
                }
                let subRowHtml = legPartsHtml ? ('<div class="foqa-debrief-sub">' + legPartsHtml + '</div>') : '';

                foqaBarEl.className = "dispatch-foqa-debrief is-duty-complete";
                foqaBarEl.style.display = "";
                foqaBarEl.innerHTML =
                    '<div class="foqa-debrief-top">' +
                        '<div class="foqa-debrief-left">' +
                            '<span class="foqa-debrief-lead">' + (dPlanned > 1 ? 'ROTATION COMPLETE' : 'LEG COMPLETE') + '</span>' +
                            buildPanelSplitGradeHtml(dGrade, dScore) +
                            metricsHtml +
                        '</div>' +
                        '<div class="foqa-debrief-right">' +
                            ptsPillHtml +
                            badgePillHtml +
                        '</div>' +
                    '</div>' +
                    subRowHtml;
                isFoqaDebriefVisible = true;
            } else if (isViewingCompletedLeg && (debriefRes || debriefPtsVal > 0)) {
                let scNum = (debriefRes && debriefRes.leg_score != null) ? Math.round(Number(debriefRes.leg_score)) : null;
                let gr = String((debriefRes && debriefRes.leg_grade) || "B").toUpperCase();
                let metricsHtml = "";
                if (debriefRes && debriefRes.touchdown_fpm != null) {
                    metricsHtml += '<span class="foqa-metric-item">' + Math.round(Number(debriefRes.touchdown_fpm)) + ' FPM</span>';
                }
                if (debriefRes && debriefRes.runway_geometry_available && debriefRes.centerline_m != null) {
                    metricsHtml += '<span class="foqa-metric-item is-muted">' + Number(debriefRes.centerline_m).toFixed(1) + 'M CL</span>';
                }
                let ptsPillHtml = debriefPtsVal > 0
                    ? ('<span class="foqa-pts-pill">+' + formatNumWithCommas(Math.round(debriefPtsVal)) + ' PTS</span>')
                    : '';

                let tagsHtml = "";
                let tChips = "";
                let chalOutcomesPanel = [];
                if (debriefRes && Array.isArray(debriefRes.challenge_outcomes) && debriefRes.challenge_outcomes.length > 0) {
                    chalOutcomesPanel = debriefRes.challenge_outcomes;
                } else if (byLegDebrief && Array.isArray(byLegDebrief.challenge_outcomes) && byLegDebrief.challenge_outcomes.length > 0) {
                    chalOutcomesPanel = byLegDebrief.challenge_outcomes;
                } else if (sameRotDebrief && Number(sameRotDebrief.leg_index) === targetIdx && Array.isArray(sameRotDebrief.challenge_outcomes)) {
                    chalOutcomesPanel = sameRotDebrief.challenge_outcomes;
                } else if (focusLg.points_result && focusLg.points_result.points_breakdown && Array.isArray(focusLg.points_result.points_breakdown.challenge_outcomes)) {
                    chalOutcomesPanel = focusLg.points_result.points_breakdown.challenge_outcomes;
                }
                let balkedPanelList = (debriefRes && Array.isArray(debriefRes.balked_landings)) ? debriefRes.balked_landings : [];
                if (balkedPanelList.length > 0) {
                    let b0 = balkedPanelList[0] || {};
                    let b0Fpm = (b0.fpm != null) ? (Math.round(Number(b0.fpm)) + " FPM") : "TOUCH";
                    let bPen = Number(debriefRes.balked_landing_pts_delta || (debriefRes.balked_landing_hard ? -25 : -10));
                    let fFpm = (debriefRes && debriefRes.touchdown_fpm != null) ? (Math.round(Number(debriefRes.touchdown_fpm)) + " FPM") : "--";
                    let bTip = escapeHtmlSafe(sanitizeCoherentText("Balked Landing (Attempt #1): " + b0Fpm + " | Final Touchdown (Attempt #" + (balkedPanelList.length + 1) + "): " + fFpm));
                    tChips += '<span class="foqa-tag-pill is-warn" title="' + bTip + '" data-scx-tip="' + bTip + '">' + escapeHtmlSafe("BALKED #1 " + b0Fpm + " (" + bPen + " PTS)") + '</span>';
                }
                for (let ci = 0; ci < Math.min(3, chalOutcomesPanel.length); ci++) {
                    let co = chalOutcomesPanel[ci];
                    if (!co || typeof co !== "object") continue;
                    if (balkedPanelList.length > 0 && String(co.code || "").toUpperCase() === "BALKED_LANDING") continue;
                    let cPass = !!co.passed;
                    let cDelta = Math.round(Number(co.pts_delta || 0));
                    let cDeltaTxt = cPass ? ("+" + Math.abs(cDelta)) : ("-" + Math.abs(cDelta));
                    let cLbl = sanitizeCoherentText(String(co.short_label || co.label || "").toUpperCase());
                    if (!cLbl) continue;
                    let cCls = cPass ? "foqa-tag-pill is-chal-pass" : "foqa-tag-pill is-chal-fail";
                    let cTip = escapeHtmlSafe(sanitizeCoherentText((co.label || cLbl) + " " + (co.outcome_text || cDeltaTxt) + " - " + (co.reason || "")));
                    tChips += '<span class="' + cCls + '" title="' + cTip + '" data-scx-tip="' + cTip + '">' + escapeHtmlSafe(cLbl + " " + cDeltaTxt) + '</span>';
                }
                let rawTags = (debriefRes && Array.isArray(debriefRes.notable_tags)) ? debriefRes.notable_tags : [];
                let maxNotable = chalOutcomesPanel.length > 0 ? 2 : 3;
                if (rawTags.length > 0) {
                    for (let ti = 0; ti < Math.min(maxNotable, rawTags.length); ti++) {
                        let tStr = sanitizeCoherentText(String(rawTags[ti] || "").toUpperCase());
                        if (!tStr) continue;
                        if (balkedPanelList.length > 0 && tStr.indexOf("BALKED") >= 0) continue;
                        let isGoodTag = (tStr.indexOf("GOOD") >= 0);
                        let isSimRateTag = (tStr.indexOf("SIM RATE") >= 0);
                        let isWxTag = (tStr.indexOf("XWIND") >= 0 || tStr.indexOf("TAILWIND") >= 0 || tStr.indexOf("LOW VIS") >= 0 || tStr.indexOf("GUSTY") >= 0 || tStr.indexOf("PRECIP") >= 0);
                        let tCls = isGoodTag ? "foqa-tag-pill is-good" : (isSimRateTag ? "foqa-tag-pill is-simrate" : (isWxTag ? "foqa-tag-pill" : "foqa-tag-pill is-warn"));
                        tChips += '<span class="' + tCls + '">' + escapeHtmlSafe(tStr) + '</span>';
                    }
                }
                if (tChips) tagsHtml = '<div class="foqa-debrief-tags">' + tChips + '</div>';

                // Permanent Completed Leg Recap (NO 'X' dismiss button!)
                foqaBarEl.className = "dispatch-foqa-debrief";
                foqaBarEl.style.display = "";
                foqaBarEl.innerHTML =
                    '<div class="foqa-debrief-top">' +
                        '<div class="foqa-debrief-left">' +
                            '<span class="foqa-debrief-lead">LEG COMPLETE</span>' +
                            (debriefRes ? buildPanelSplitGradeHtml(gr, scNum) : '') +
                            metricsHtml +
                        '</div>' +
                        '<div class="foqa-debrief-right">' +
                            ptsPillHtml +
                            badgePillHtml +
                        '</div>' +
                    '</div>' +
                    tagsHtml;
                isFoqaDebriefVisible = true;
            } else {
                foqaBarEl.className = "dispatch-foqa-debrief hidden";
                foqaBarEl.style.display = "none";
                foqaBarEl.innerHTML = "";
            }
        }

        // 3. NATIVE GSX PRO DEBOARDING NOTICE (ACTIVE LEG 2+ ONLY!)
        let gsxBarEl = document.getElementById("dispatch-gsx-guard-bar");
        if (gsxBarEl) {
            if (isViewingActiveLeg && isGsxDeboardingActive) {
                gsxBarEl.className = "dispatch-gsx-guard is-warning";
                gsxBarEl.style.display = "";
                gsxBarEl.textContent = "GSX DEBOARDING IN PROGRESS - WAIT BEFORE NEXT OFP";
            } else {
                gsxBarEl.className = "dispatch-gsx-guard hidden";
                gsxBarEl.style.display = "none";
                gsxBarEl.textContent = "";
            }
        }

        // 3A. PRIMARY SIMBRIEF ACTION BAR (ACTIVE LEG ON GROUND ONLY — COMPLETELY HIDDEN ON PAST & FUTURE LEGS)
        let isActiveLegAirborne = Boolean(
            isViewingActiveLeg &&
            (curPhaseUp === "AIRBORNE" || curPhaseUp === "TAXI_IN" || focusOooi.off_min != null)
        );
        let isActionBarVisible = Boolean(isViewingActiveLeg && !isActiveLegAirborne && !allLegsCompleted);
        let actionBarEl = document.getElementById("dispatch-action-bar");
        if (actionBarEl) {
            actionBarEl.className = isActionBarVisible ? "dispatch-action-bar" : "dispatch-action-bar hidden";
            actionBarEl.style.display = isActionBarVisible ? "" : "none";
        }

        let btnEl = document.getElementById("dispatch-next-ofp-btn");
        let btnLbl = document.getElementById("dispatch-next-ofp-btn-label");
        if (btnEl && btnLbl && isActionBarVisible && !isDispatchOfpRequestInFlight) {
            let tLg = legs[targetIdx] || legs[0] || {};
            let routePair = (tLg.dep_icao || "") + " -> " + (tLg.arr_icao || "");
            let isAlreadyGenerated = Boolean(dispSet[targetIdx] || targetIdx === actIdx);
            if (genStatus === "generating") {
                let gNum = (genIdx >= 0 ? genIdx : targetIdx) + 1;
                btnEl.className = "dispatch-ofp-btn is-generating";
                btnLbl.textContent = "GENERATING LEG " + gNum + " OFP ON SIMBRIEF...";
            } else if (!isAlreadyGenerated) {
                btnEl.className = "dispatch-ofp-btn";
                btnLbl.textContent = "GENERATE LEG " + (targetIdx + 1) + " OFP (" + routePair + ")";
            } else {
                btnEl.className = "dispatch-ofp-btn is-regenerate";
                btnLbl.textContent = "REGENERATE LEG " + (targetIdx + 1) + " OFP (" + routePair + ")";
            }
            btnEl.removeAttribute("data-scx-tip");
            btnEl.removeAttribute("title");
        }

        // 4. DE-DUPLICATED COMPACT ACTIVE OFP BRIEFING CARD (ACTIVE LEG ONLY — HIDDEN ON COMPLETED & FUTURE LEGS!)
        let ofpCard = document.getElementById("dispatch-active-ofp-card");
        let showOfpCardNow = Boolean(isViewingActiveLeg && selectedOfp && selectedOfp.orig_icao && selectedOfp.dest_icao);
        if (ofpCard) {
            if (showOfpCardNow) {
                let isLiveActiveForLeg = (targetIdx === actIdx) || (actIdx < 0 && rot.active_ofp && selectedOfp === rot.active_ofp);
                ofpCard.className = isLiveActiveForLeg ? "dispatch-ofp-card is-live-card" : "dispatch-ofp-card";
                ofpCard.style.display = "";

                let readyBadge = document.getElementById("dispatch-ofp-ready-badge");
                if (readyBadge) {
                    if (isLiveActiveForLeg) {
                        readyBadge.className = "dispatch-ofp-ready-badge is-live";
                        readyBadge.textContent = "SIMBRIEF READY";
                    } else {
                        readyBadge.className = "dispatch-ofp-ready-badge is-cached";
                        readyBadge.textContent = "CACHED OFP";
                    }
                    readyBadge.removeAttribute("data-scx-tip");
                    readyBadge.removeAttribute("title");
                }

                let rwyPairEl = document.getElementById("dispatch-ofp-rwy-pair");
                if (rwyPairEl) {
                    let oStr = selectedOfp.orig_rwy ? (selectedOfp.orig_icao + " / " + selectedOfp.orig_rwy) : selectedOfp.orig_icao;
                    let dStr = selectedOfp.dest_rwy ? (selectedOfp.dest_icao + " / " + selectedOfp.dest_rwy) : selectedOfp.dest_icao;
                    rwyPairEl.innerHTML = '<span>' + escapeHtmlSafe(oStr) + '</span>' + SCX_SVG_ARROW_LG + '<span>' + escapeHtmlSafe(dStr) + '</span>';
                }

                let altnBadgeEl = document.getElementById("dispatch-ofp-altn-badge");
                if (altnBadgeEl) {
                    if (selectedOfp.altn_icao) {
                        altnBadgeEl.textContent = "ALTN: " + selectedOfp.altn_icao;
                    } else {
                        altnBadgeEl.textContent = "NO ALTN";
                    }
                }

                let timesEl = document.getElementById("dispatch-ofp-times");
                if (timesEl) {
                    let eteTxt = String(selectedOfp.ete_str || "--");
                    let outTxt = String(selectedOfp.sched_out_utc || "");
                    // OFP planned for another departure time (the pilot changed the clock since): say so.
                    let shownLeg = (Array.isArray(rot.legs) && rot.legs[targetIdx]) ? rot.legs[targetIdx] : null;
                    if (outTxt && shownLeg && shownLeg.ofp_std_stale_hhmm) outTxt += " (OLD STD, SEND LEG AGAIN)";
                    timesEl.textContent = outTxt ? ("ETE " + eteTxt + " | " + outTxt) : ("ETE " + eteTxt);
                }

                let unit = String(selectedOfp.units || "KG").toUpperCase();
                let flCiEl = document.getElementById("dispatch-ofp-fl-ci");
                if (flCiEl) {
                    flCiEl.textContent = String(selectedOfp.cruise_fl || "--") + " / CI " + String(selectedOfp.cost_index || "AUTO");
                }

                let fuelEl = document.getElementById("dispatch-ofp-fuel");
                let savedFuelNoteEl = document.getElementById("dispatch-ofp-saved-fuel");
                if (fuelEl) {
                    let planVal = Math.round(Number(selectedOfp.block_fuel) || 0);
                    let planFmt = formatNumWithCommas(planVal);
                    let rawLiveFk = (tRoot && tRoot.live_fuel_kg != null && isFinite(Number(tRoot.live_fuel_kg)))
                        ? Number(tRoot.live_fuel_kg)
                        : ((rot && rot.live_fuel_kg != null && isFinite(Number(rot.live_fuel_kg))) ? Number(rot.live_fuel_kg) : null);
                    let rawSavedFk = (rot && rot.saved_fuel_kg != null && isFinite(Number(rot.saved_fuel_kg)))
                        ? Number(rot.saved_fuel_kg)
                        : ((tRoot && tRoot.saved_fuel_kg != null && isFinite(Number(tRoot.saved_fuel_kg))) ? Number(tRoot.saved_fuel_kg) : null);
                    let fuelRestSt = String((rot && rot.fuel_restored_status) || (tRoot && tRoot.fuel_restored_status) || "");
                    let isLbs = (unit === "LBS" || unit === "LB");
                    let tolVal = isLbs ? Math.round(250 * 2.20462262) : 250;
                    let liveVal = null;
                    if (rawLiveFk !== null && rawLiveFk >= 0) {
                        liveVal = isLbs ? Math.round(rawLiveFk * 2.20462262) : Math.round(rawLiveFk);
                        let isFuelLow = (planVal > 0 && liveVal < (planVal - tolVal));
                        let liveCls = isFuelLow ? "ofp-fuel-live is-low" : "ofp-fuel-live is-ready";
                        fuelEl.innerHTML =
                            '<span class="' + liveCls + '">' + escapeHtmlSafe(formatNumWithCommasAllowZero(liveVal)) + '</span>' +
                            '<span class="ofp-fuel-sep">/</span>' +
                            '<span class="ofp-fuel-plan">' + escapeHtmlSafe(planFmt + " " + unit) + '</span>';
                    } else {
                        fuelEl.innerHTML =
                            '<span class="ofp-fuel-sep">-- /</span>' +
                            '<span class="ofp-fuel-plan"> ' + escapeHtmlSafe(planFmt + " " + unit) + '</span>';
                    }
                    if (savedFuelNoteEl) {
                        let notRefueledYet = (liveVal === null || planVal <= 0 || liveVal < (planVal - tolVal));
                        let tankDiffersFromSaved = (rawLiveFk === null || Math.abs(rawLiveFk - (rawSavedFk || 0)) > 150);
                        let showSavedNote = Boolean(
                            rawSavedFk !== null && rawSavedFk > 0 && notRefueledYet &&
                            (fuelRestSt === "external_override" || fuelRestSt === "pending" || fuelRestSt === "verifying" || tankDiffersFromSaved)
                        );
                        if (showSavedNote) {
                            let savedDisp = isLbs ? Math.round(rawSavedFk * 2.20462262) : Math.round(rawSavedFk);
                            savedFuelNoteEl.textContent = "SAVED: " + formatNumWithCommas(savedDisp) + " " + unit;
                            savedFuelNoteEl.className = "ofp-saved-fuel-note";
                        } else {
                            savedFuelNoteEl.textContent = "";
                            savedFuelNoteEl.className = "ofp-saved-fuel-note hidden";
                        }
                    }
                }

                let zfwEl = document.getElementById("dispatch-ofp-zfw");
                if (zfwEl) {
                    zfwEl.textContent = formatWeightTonnesOrUnit(selectedOfp.est_zfw, unit);
                }

                let payloadEl = document.getElementById("dispatch-ofp-payload");
                if (payloadEl) {
                    payloadEl.textContent = formatWeightTonnesOrUnit(selectedOfp.payload, unit);
                }

                let routeTxtEl = document.getElementById("dispatch-ofp-route-text");
                if (routeTxtEl) {
                    routeTxtEl.textContent = String(selectedOfp.route || "DIRECT");
                }
            } else {
                ofpCard.className = "dispatch-ofp-card hidden";
                ofpCard.style.display = "none";
            }
        }

        // 3b. CONDITIONAL AIRCRAFT EFB / MCDU SIMBRIEF REIMPORT REMINDER BANNER (ACTIVE LEG ONLY!)
        let efbNoticeObj = (rot && rot.efb_reimport_notice && typeof rot.efb_reimport_notice === "object")
            ? rot.efb_reimport_notice
            : ((telemetryRoot && telemetryRoot.efb_reimport_notice && typeof telemetryRoot.efb_reimport_notice === "object")
                ? telemetryRoot.efb_reimport_notice
                : null);
        let efbNoticeId = efbNoticeObj ? String(efbNoticeObj.id || efbNoticeObj.text || "") : "";
        let efbNoticeText = efbNoticeObj ? sanitizeCoherentText(efbNoticeObj.text || "") : "";
        let isEfbBannerVisible = Boolean(isViewingActiveLeg && efbNoticeText && efbNoticeId !== dismissedEfbReimportId);
        let efbBannerEl = document.getElementById("dispatch-efb-reimport-banner");
        let efbTextEl = document.getElementById("dispatch-efb-reimport-text");
        if (efbBannerEl) {
            if (isEfbBannerVisible) {
                efbBannerEl.className = "dispatch-efb-reimport-banner";
                efbBannerEl.style.display = "flex";
                if (efbTextEl) efbTextEl.textContent = efbNoticeText;
            } else {
                efbBannerEl.className = "dispatch-efb-reimport-banner hidden";
                efbBannerEl.style.display = "none";
                if (efbTextEl) efbTextEl.textContent = "";
            }
        }

        let fbEl = document.getElementById("dispatch-rot-feedback-bar");
        if (fbEl) {
            if (isViewingActiveLeg && genStatus === "error" && genMsg) {
                fbEl.className = "dispatch-rot-feedback is-error";
                fbEl.style.display = "";
                fbEl.textContent = sanitizeCoherentText(genMsg);
            } else if (isViewingActiveLeg && genStatus === "ready" && genMsg && !showOfpCardNow) {
                fbEl.className = "dispatch-rot-feedback";
                fbEl.style.display = "";
                fbEl.textContent = sanitizeCoherentText(genMsg);
            } else {
                fbEl.className = "dispatch-rot-feedback hidden";
                fbEl.style.display = "none";
            }
        }

        let hasVisibleOfpNow = showOfpCardNow;
        let ofpRouteLenBucket = hasVisibleOfpNow
            ? ("R" + Math.max(1, Math.min(8, Math.ceil((String(selectedOfp.route || "").trim().length || 1) / 48))))
            : "0";
        let structuralKey = [
            "1",
            legViewMode,
            total > 1 ? "1" : "0",
            isActionBarVisible ? "1" : "0",
            hasVisibleOfpNow ? "1" : "0",
            hasMismatch ? "1" : "0",
            isOnBreakNow ? "1" : "0",
            (isViewingActiveLeg && isGsxDeboardingActive) ? "1" : "0",
            isFoqaDebriefVisible ? "1" : "0",
            isEfbBannerVisible ? "1" : "0",
            hasDepPillsNow ? "1" : "0",
            hasArrPillsNow ? "1" : "0",
            hasPtsPillNow ? "1" : "0",
            isPanelPauseModalOpen ? "1" : "0",
            ofpRouteLenBucket
        ].join("|");
        let structuralChanged = (wasHidden || structuralKey !== lastDispatchStructuralKey);
        if (structuralChanged) {
            lastDispatchStructuralKey = structuralKey;
        }

        if (wasHidden || sig !== lastDispatchRotSig) {
            lastDispatchRotSig = sig;
            notifyHeight(true);
        }
        if (structuralChanged && activeEfbTab === "flight") {
            scheduleMsfsHeightFit("dispatchLayout");
        }
    }

    let consecutiveFailures = 0;
    let isPollingTelemetry = false;
    let activeTelemetryXhr = null;
    let pollStartTs = 0;
    let telemetryPollSeq = 0;
    const DISCONNECT_FAILURE_THRESHOLD = 5;
    const POLL_STUCK_FAILSAFE_MS = 3500;
    let lastNotifiedHeight = 0;
    let lastDispatchStructuralKey = "";
    let dismissedFoqaDebriefKey = "";
    let dismissedEfbReimportId = "";

    window.onDismissEfbReimportClick = function (ev) {
        if (ev && typeof ev.stopPropagation === "function") ev.stopPropagation();
        let curNotice = (lastDispatchRotPayload && lastDispatchRotPayload.efb_reimport_notice)
            ? lastDispatchRotPayload.efb_reimport_notice
            : (lastTelemetryParityRoot && lastTelemetryParityRoot.efb_reimport_notice ? lastTelemetryParityRoot.efb_reimport_notice : null);
        if (curNotice) {
            dismissedEfbReimportId = String(curNotice.id || curNotice.text || "");
        }
        if (lastDispatchRotPayload) lastDispatchRotPayload.efb_reimport_notice = null;
        if (lastTelemetryParityRoot) lastTelemetryParityRoot.efb_reimport_notice = null;
        let efbBannerEl = document.getElementById("dispatch-efb-reimport-banner");
        if (efbBannerEl) {
            efbBannerEl.className = "dispatch-efb-reimport-banner hidden";
            efbBannerEl.style.display = "none";
        }
        try {
            let xhr = new XMLHttpRequest();
            xhr.open("POST", getApiBase() + "/rotation/dismiss_reimport_notice", true);
            xhr.timeout = 2500;
            xhr.setRequestHeader("Content-Type", "application/json");
            xhr.send("{}");
        } catch (e) {}
        if (lastDispatchRotPayload) {
            updateDispatchRotationUI(lastDispatchRotPayload, lastTelemetryParityRoot);
        } else {
            notifyHeight(true);
            scheduleMsfsHeightFit("dispatchLayout");
        }
    };

    window.onDismissFoqaDebriefClick = function (key, ev) {
        if (ev && typeof ev.stopPropagation === "function") ev.stopPropagation();
        dismissedFoqaDebriefKey = String(key || "");
        if (lastDispatchRotPayload) {
            updateDispatchRotationUI(lastDispatchRotPayload);
        }
    };

    function measureVisibleChildrenHeightSum(containerEl, extraPad) {
        if (!containerEl || !containerEl.children) return 0;
        let sum = Number(extraPad || 0);
        let chList = containerEl.children;
        let visibleCount = 0;
        for (let i = 0; i < chList.length; i++) {
            let ch = chList[i];
            if (!ch || (ch.classList && ch.classList.contains("hidden")) || (ch.style && ch.style.display === "none")) continue;
            let pos = "";
            let mt = 0;
            let mb = 8;
            try {
                if (typeof window.getComputedStyle === "function") {
                    let cs = window.getComputedStyle(ch);
                    if (cs) {
                        if (cs.display === "none") continue;
                        pos = cs.position || "";
                        let pMt = parseFloat(cs.marginTop);
                        let pMb = parseFloat(cs.marginBottom);
                        mt = isFinite(pMt) ? pMt : 0;
                        mb = isFinite(pMb) ? pMb : 0;
                    }
                }
            } catch (e) {}
            if (pos === "absolute" || pos === "fixed") continue;
            let rh = 0;
            try { rh = Math.ceil(ch.getBoundingClientRect().height); } catch (e) {}
            let h = Math.max(rh || 0, ch.offsetHeight || 0, ch.scrollHeight || 0);
            if (h <= 0) continue;
            sum += h + mt + mb;
            visibleCount++;
        }
        return visibleCount > 0 ? Math.ceil(sum) : 0;
    }

    function measureNaturalContentHeight() {
        let connView = document.getElementById("connected-view");
        let isConn = (connView && connView.style.display !== "none" && !connView.classList.contains("hidden"));
        if (!isConn) {
            let discView = document.getElementById("disconnected-view");
            let dh = discView ? (Math.ceil(discView.getBoundingClientRect().height) || discView.offsetHeight || 150) : 150;
            return Math.max(150, dh + 16);
        }
        let tabBar = document.getElementById("scx-efb-tabbar");
        let activePane = document.getElementById("tab-pane-" + activeEfbTab);
        if (tabBar && activePane) {
            // Temporarily un-stretch connected-view & activePane so shrinking from a tall view (L3 + OFP)
            // down to a short view (L2 recap / L4 future / compact tab) NEVER reads back the old viewport height!
            try {
                if (connView.style) {
                    connView.style.height = "auto";
                    connView.style.maxHeight = "none";
                    connView.style.flex = "0 0 auto";
                }
                if (activePane.style) {
                    activePane.style.height = "auto";
                    activePane.style.maxHeight = "none";
                }
                let tbH = 0;
                try { tbH = Math.ceil(tabBar.getBoundingClientRect().height); } catch (e) {}
                tbH = Math.max(tbH || 0, tabBar.offsetHeight || 0, 48);

                // Measure true natural content height purely from visible in-flow children (NEVER Math.max against stale stretched pane viewport!)
                let measuredPaneH = 0;
                if (activeEfbTab === "flight") {
                    let rotSec = document.getElementById("dispatch-rotation-section");
                    if (rotSec && !rotSec.classList.contains("hidden") && rotSec.style.display !== "none") {
                        measuredPaneH = measureVisibleChildrenHeightSum(rotSec, 20);
                    } else {
                        measuredPaneH = measureVisibleChildrenHeightSum(activePane, 20);
                    }
                } else {
                    measuredPaneH = measureVisibleChildrenHeightSum(activePane, 20);
                }

                if (measuredPaneH <= 0) {
                    let fallbackRectH = 0;
                    try { fallbackRectH = Math.ceil(activePane.getBoundingClientRect().height); } catch (e) {}
                    measuredPaneH = Math.max(fallbackRectH || 0, activePane.offsetHeight || 0, activePane.scrollHeight || 0, 120);
                }
                return Math.max(150, Math.ceil(tbH + Math.max(measuredPaneH, 90) + 6));
            } finally {
                if (connView.style) {
                    connView.style.height = "";
                    connView.style.maxHeight = "";
                    connView.style.flex = "";
                }
                if (activePane.style) {
                    activePane.style.height = "";
                    activePane.style.maxHeight = "";
                }
            }
        }
        let sum = 6;
        let children = connView.children;
        let visibleCount = 0;
        for (let i = 0; i < children.length; i++) {
            let ch = children[i];
            if (!ch || ch.classList.contains("hidden") || ch.style.display === "none") continue;
            let rectH = 0;
            try { rectH = Math.ceil(ch.getBoundingClientRect().height); } catch (e) {}
            let h = rectH || ch.offsetHeight || 0;
            if (h <= 0) continue;
            sum += h;
            visibleCount++;
        }
        if (visibleCount === 0) return 180;
        return Math.max(150, Math.ceil(sum));
    }
    window.sceneryxMeasureNaturalHeight = measureNaturalContentHeight;

    function isDesktopPreview() {
        try {
            if (typeof Coherent !== "undefined") return false;
            if (window.location && window.location.protocol === "coui:") return false;
            if (window.location && window.location.pathname && window.location.pathname.indexOf("SceneryX_Remote.html") !== -1 && window.location.search.indexOf("preview=1") === -1) return false;
            return !!(window.parent && window.parent !== window);
        } catch (e) {
            return false;
        }
    }

    let pendingMsfsHeightRaf = null;
    let pendingMsfsHeightRaf2 = null;

    function scheduleMsfsHeightFit(reason) {
        // MSFS 2024 Both-axis resize (prop 9=3, resize="both", content-fit="true") + discrete content auto-height.
        // Fires ONLY on discrete state changes (panel open, tab switch, OFP load/regen, debrief dismiss, drawer/leg switch)
        // and NEVER on 1Hz pollTelemetry or window.onresize, so manual horizontal/vertical drag is never fought!
        if (isDesktopPreview()) return;
        if (typeof Coherent === "undefined" || typeof Coherent.trigger !== "function") return;
        if (!window.__scxPanelActive) return;

        let ingameUi = document.getElementById("SceneryX_Remote");
        if (!ingameUi) return;
        if (
            ingameUi.minimized ||
            ingameUi.classList.contains("minimized") ||
            ingameUi.classList.contains("animating") ||
            ingameUi.classList.contains("panelInactive") ||
            ingameUi.classList.contains("panelInvisible")
        ) {
            return;
        }

        if (pendingMsfsHeightRaf !== null) {
            try {
                if (typeof cancelAnimationFrame === "function") cancelAnimationFrame(pendingMsfsHeightRaf);
                else clearTimeout(pendingMsfsHeightRaf);
            } catch (e) {}
            pendingMsfsHeightRaf = null;
        }
        if (pendingMsfsHeightRaf2 !== null) {
            try {
                if (typeof cancelAnimationFrame === "function") cancelAnimationFrame(pendingMsfsHeightRaf2);
                else clearTimeout(pendingMsfsHeightRaf2);
            } catch (e) {}
            pendingMsfsHeightRaf2 = null;
        }

        function runOneShotFit() {
            pendingMsfsHeightRaf = null;
            pendingMsfsHeightRaf2 = null;
            if (!window.__scxPanelActive) return;
            let ui = document.getElementById("SceneryX_Remote");
            if (!ui) return;
            if (
                ui.minimized ||
                ui.classList.contains("minimized") ||
                ui.classList.contains("animating") ||
                ui.classList.contains("panelInactive") ||
                ui.classList.contains("panelInvisible")
            ) {
                return;
            }
            try {
                let headerEl = ui.querySelector("ingame-ui-header");
                let hdrH = 34;
                if (headerEl) {
                    try { hdrH = Math.ceil(headerEl.getBoundingClientRect().height) || headerEl.offsetHeight || 34; } catch (e) {}
                }
                let naturalH = measureNaturalContentHeight();
                let maxScreenH = 980;
                try {
                    if (window.screen && window.screen.availHeight > 400) {
                        maxScreenH = Math.floor(window.screen.availHeight * 0.90);
                    }
                } catch (e) {}
                let targetH = Math.min(maxScreenH, Math.max(180, naturalH + hdrH + 14));
                let pid = ui.panelID || ui.getAttribute("panel-id") || "PANEL_SCENERYX";
                // Clear any stale inline height on <ingame-ui> wrappers so CSS height:auto hugs exact content height
                try {
                    if (ui.style && ui.style.height) ui.style.height = "";
                    let wr = ui.querySelector && ui.querySelector(".ingameUiWrapper");
                    if (wr && wr.style && wr.style.height) wr.style.height = "";
                    let ct = ui.querySelector && ui.querySelector(".ingameUiContent");
                    if (ct && ct.style && ct.style.height) ct.style.height = "";
                    if (ui.getAttribute && ui.getAttribute("content-fit") !== "true") {
                        ui.setAttribute("content-fit", "true");
                    }
                } catch (e) {}
                // Strictly use direct UPDATE_PANEL_HEIGHT (NEVER call ui.sendUpdatePanelSize() afterwards,
                // which re-reads the old compressed viewport rect and clips FLIGHT right under L1..L4!)
                Coherent.trigger("UPDATE_PANEL_HEIGHT", pid, targetH);
                try {
                    if (typeof ui.updateHeight === "function") ui.updateHeight();
                } catch (e) {}
            } catch (e) {}
        }

        if (typeof requestAnimationFrame === "function") {
            pendingMsfsHeightRaf = requestAnimationFrame(function () {
                pendingMsfsHeightRaf = null;
                pendingMsfsHeightRaf2 = requestAnimationFrame(runOneShotFit);
            });
        } else {
            pendingMsfsHeightRaf = setTimeout(runOneShotFit, 16);
        }
    }
    window.sceneryxFitMsfsHeight = scheduleMsfsHeightFit;

    function notifyHeight(forceUpdate) {
        // 1. Desktop Preview iframe ONLY: auto-fit notification to parent floating preview window
        if (isDesktopPreview()) {
            if (document.body && !document.body.classList.contains("is-desktop-preview")) {
                document.body.classList.add("is-desktop-preview");
            }
            let naturalH = measureNaturalContentHeight();
            if (forceUpdate === true || Math.abs(naturalH - lastNotifiedHeight) >= 2) {
                lastNotifiedHeight = naturalH;
                window.parent.postMessage({ type: "SCENERYX_PANEL_RESIZE", height: naturalH }, "*");
            }
            return;
        }

        // 2. Native MSFS 2020/2024 (2D & VR): keep title & resize="both" synced here (NEVER trigger UPDATE_PANEL_HEIGHT on 1Hz poll!)
        let ingameUi = document.getElementById("SceneryX_Remote");
        if (!ingameUi) return;

        if (ingameUi.getAttribute("title") !== "SCENERY X") {
            ingameUi.setAttribute("title", "SCENERY X");
        }
        if (ingameUi.getAttribute("resize") !== "both") {
            ingameUi.setAttribute("resize", "both");
        }
        let headerEl = ingameUi.querySelector("ingame-ui-header");
        if (headerEl && headerEl.getAttribute("title") !== "SCENERY X") {
            headerEl.setAttribute("title", "SCENERY X");
        }
    }
    window.sceneryxNotifyHeight = notifyHeight;
    window.sceneryxForcePanelHeight = function () {
        lastNotifiedHeight = 0;
        notifyHeight(true);
    };

    function abortActiveTelemetryXhr() {
        let oldXhr = activeTelemetryXhr;
        activeTelemetryXhr = null;
        isPollingTelemetry = false;
        pollStartTs = 0;
        if (oldXhr) {
            try {
                oldXhr.onload = null;
                oldXhr.onerror = null;
                oldXhr.ontimeout = null;
                oldXhr.onabort = null;
                oldXhr.abort();
            } catch (e) {}
        }
    }
    window.__scxAbortTelemetryXhr = abortActiveTelemetryXhr;

    function pollTelemetry(forceImmediate) {
        try {
            let nowTs = Date.now();
            if (forceImmediate === true) {
                abortActiveTelemetryXhr();
            } else if (isPollingTelemetry) {
                if (pollStartTs > 0 && (nowTs - pollStartTs) > POLL_STUCK_FAILSAFE_MS) {
                    // CoherentGT hard failsafe: unstick any XHR silently suspended/aborted by the engine
                    abortActiveTelemetryXhr();
                } else {
                    return;
                }
            }
            isPollingTelemetry = true;
            pollStartTs = nowTs;
            let reqSeq = ++telemetryPollSeq;
            let url = getApiBase() + "/telemetry?t=" + nowTs;

            function handleSuccess(data) {
                if (reqSeq !== telemetryPollSeq) return;
                try {
                    consecutiveFailures = 0;
                    let wasOffline = !isConnected;
                    setConnectedState(true);
                    if (wasOffline) {
                        setActiveEfbTab(activeEfbTab, { skipPersist: true, skipNotify: true, skipFit: true });
                    }
                    try {
                        updateTelemetryUI(data);
                    } catch (e) {
                        console.error("[SceneryX] UI update error:", e);
                    }
                    if (wasOffline) {
                        notifyHeight(true);
                        scheduleMsfsHeightFit("onlinePopulated");
                    }
                } finally {
                    if (reqSeq === telemetryPollSeq) {
                        isPollingTelemetry = false;
                        pollStartTs = 0;
                        activeTelemetryXhr = null;
                    }
                }
            }

            function handleFailure(isAbort) {
                if (reqSeq !== telemetryPollSeq) return;
                try {
                    if (isAbort === true && !window.__scxPanelActive) {
                        // Panel was intentionally hidden while XHR was in-flight; do not penalize as offline!
                        return;
                    }
                    consecutiveFailures++;
                    let isExplicitPreview = (typeof window !== "undefined" && window.location && window.location.search && window.location.search.indexOf("preview=1") !== -1);
                    if (isExplicitPreview && consecutiveFailures >= 2) {
                        setConnectedState(true);
                        updateTelemetryUI({
                            app_running: true,
                            perf: {
                                displayed_fps: 72,
                                fps: 36,
                                main_thread_ms: 13.8,
                                frame_pacing: "OPTIMAL"
                            },
                            smart_lod: {
                                active: false,
                                current_tlod: currentTlodLive || 100,
                                current_olod: currentOlodLive || 100,
                                tlod_base: currentTlodFloor || 100,
                                tlod_target: currentTlodCruise || 200,
                                tlod_altitude: currentTlodAlt || 3000,
                                olod_base: currentOlodFloor || 100,
                                olod_target: currentOlodCruise || 200,
                                olod_altitude: currentOlodAlt || 3000
                            },
                            gpu_util_pct: 82,
                            gpu_temp_c: 62,
                            cpu_pct: 44,
                            cpu_temp_c: 58,
                            vram_used_gb: 7.4,
                            vram_total_gb: 16.0,
                            rolling_cache_gb: 12.5,
                            blackbox_recording: false
                        });
                        notifyHeight();
                        return;
                    }
                    // Strict 5-strike offline grace period (~6s): transient hiccups NEVER flash "Please launch Scenery X"!
                    if (consecutiveFailures >= DISCONNECT_FAILURE_THRESHOLD) {
                        setConnectedState(false);
                    }
                } finally {
                    if (reqSeq === telemetryPollSeq) {
                        isPollingTelemetry = false;
                        pollStartTs = 0;
                        activeTelemetryXhr = null;
                    }
                }
            }

            tryXhr(url, reqSeq, handleSuccess, handleFailure);
        } catch (err) {
            isPollingTelemetry = false;
            pollStartTs = 0;
            activeTelemetryXhr = null;
        }
    }
    window.__scxPollTelemetry = pollTelemetry;

    window.onScxRetryConnectionClick = function (ev) {
        if (ev && typeof ev.stopPropagation === "function") ev.stopPropagation();
        consecutiveFailures = 0;
        pollTelemetry(true);
    };

    function tryXhr(url, reqSeq, onSuccess, onError) {
        try {
            let xhr = new XMLHttpRequest();
            activeTelemetryXhr = xhr;
            let settled = false;
            function finishSuccess(data) {
                if (settled) return;
                settled = true;
                if (activeTelemetryXhr === xhr) activeTelemetryXhr = null;
                onSuccess(data);
            }
            function finishError(isAbort) {
                if (settled) return;
                settled = true;
                if (activeTelemetryXhr === xhr) activeTelemetryXhr = null;
                onError(isAbort === true);
            }
            xhr.open("GET", url, true);
            xhr.timeout = 2500;
            xhr.onload = function () {
                if (reqSeq !== telemetryPollSeq) {
                    settled = true;
                    return;
                }
                if (xhr.status >= 200 && xhr.status < 300) {
                    try {
                        let data = JSON.parse(xhr.responseText);
                        finishSuccess(data);
                    } catch (e) {
                        finishError(false);
                    }
                } else {
                    finishError(false);
                }
            };
            xhr.onerror = function () { finishError(false); };
            xhr.ontimeout = function () { finishError(false); };
            xhr.onabort = function () { finishError(true); };
            xhr.send();
        } catch (e) {
            onError(false);
        }
    }

    function drawSparkline() {
        let canvas = document.getElementById("fps-sparkline-canvas");
        if (!canvas || !canvas.getContext) return;

        let ctx = canvas.getContext("2d");
        let w = canvas.width;
        let h = canvas.height;

        ctx.clearRect(0, 0, w, h);

        if (fpsHistory.length < 2) {
            ctx.beginPath();
            ctx.setLineDash([4, 4]);
            ctx.moveTo(0, Math.floor(h / 2));
            ctx.lineTo(w, Math.floor(h / 2));
            ctx.strokeStyle = "#334155";
            ctx.lineWidth = 1;
            ctx.stroke();
            ctx.setLineDash([]);
            let elDelta = document.getElementById("fps-delta-label");
            if (elDelta) {
                elDelta.textContent = pt("standby");
                elDelta.className = "delta-label delta-neutral";
            }
            return;
        }

        let minVal = 999999;
        let maxVal = -999999;
        for (let i = 0; i < fpsHistory.length; i++) {
            let val = fpsHistory[i];
            if (val < minVal) minVal = val;
            if (val > maxVal) maxVal = val;
        }

        if (maxVal - minVal < 4) {
            maxVal += 2;
            minVal = Math.max(0, minVal - 2);
        }

        let range = maxVal - minVal || 1;
        let stepX = w / (MAX_HISTORY_POINTS - 1);
        let startIdx = MAX_HISTORY_POINTS - fpsHistory.length;

        let grad = ctx.createLinearGradient(0, 0, 0, h);
        grad.addColorStop(0, "rgba(2, 132, 199, 0.4)");
        grad.addColorStop(1, "rgba(2, 132, 199, 0.0)");

        ctx.beginPath();
        for (let i = 0; i < fpsHistory.length; i++) {
            let x = (startIdx + i) * stepX;
            let norm = (fpsHistory[i] - minVal) / range;
            let y = h - (norm * (h - 6)) - 3;
            if (i === 0) ctx.moveTo(x, y);
            else ctx.lineTo(x, y);
        }
        ctx.lineTo((startIdx + fpsHistory.length - 1) * stepX, h);
        ctx.lineTo(startIdx * stepX, h);
        ctx.closePath();
        ctx.fillStyle = grad;
        ctx.fill();

        ctx.beginPath();
        for (let i = 0; i < fpsHistory.length; i++) {
            let x = (startIdx + i) * stepX;
            let norm = (fpsHistory[i] - minVal) / range;
            let y = h - (norm * (h - 6)) - 3;
            if (i === 0) ctx.moveTo(x, y);
            else ctx.lineTo(x, y);
        }
        ctx.strokeStyle = "#38bdf8";
        ctx.lineWidth = 2;
        ctx.stroke();

        let first = fpsHistory[0];
        let last = fpsHistory[fpsHistory.length - 1];
        let delta = Math.round(last - first);

        let elDelta = document.getElementById("fps-delta-label");
        if (elDelta) {
            if (delta > 0) {
                elDelta.textContent = "+" + delta + " FPS";
                elDelta.className = "delta-label delta-up";
            } else if (delta < 0) {
                elDelta.textContent = delta + " FPS";
                elDelta.className = "delta-label delta-down";
            } else {
                elDelta.textContent = "0 FPS";
                elDelta.className = "delta-label delta-neutral";
            }
        }
    }

    function sendToggleRequest(path, targetState, onComplete) {
        let qs = "?enabled=" + (targetState ? "true" : "false") + "&_=" + Date.now();
        let fullUrl = getApiBase() + path + qs;

        let called = false;
        let safetyTimer = null;

        function finish(data) {
            if (called) return;
            called = true;
            if (safetyTimer) {
                clearTimeout(safetyTimer);
                safetyTimer = null;
            }
            if (onComplete) onComplete(data);
        }

        safetyTimer = setTimeout(function () {
            finish({ success: true, enabled: targetState, cloud_recovery: targetState });
        }, 2200);

        try {
            let xhr = new XMLHttpRequest();
            xhr.open("GET", fullUrl, true);
            xhr.timeout = 2000;
            xhr.onload = function () {
                if (xhr.status >= 200 && xhr.status < 300) {
                    try {
                        let data = JSON.parse(xhr.responseText);
                        finish(data);
                    } catch (e) {
                        finish({ success: true, enabled: targetState, cloud_recovery: targetState });
                    }
                } else {
                    finish({ success: false, enabled: targetState, cloud_recovery: targetState });
                }
            };
            xhr.onerror = function () {
                finish({ success: false, enabled: targetState, cloud_recovery: targetState });
            };
            xhr.ontimeout = function () {
                finish({ success: false, enabled: targetState, cloud_recovery: targetState });
            };
            xhr.send();
        } catch (e) {
            finish({ success: false, enabled: targetState, cloud_recovery: targetState });
        }
    }

    function onSmartLodClick(e) {
        if (e) {
            e.preventDefault();
            e.stopPropagation();
        }
        if (currentIsExtAutoFps) return;
        let now = Date.now();
        if (now - lastSmartLodToggleTime < 250) return;
        lastSmartLodToggleTime = now;

        isUserInteracting = false;
        isSliderDragging = false;
        if (userInteractionTimeout) {
            clearTimeout(userInteractionTimeout);
            userInteractionTimeout = null;
        }
        if (debounceTimer) {
            clearTimeout(debounceTimer);
            debounceTimer = null;
        }

        let btnLod = document.getElementById("smart-lod-toggle-btn");
        let lblLod = document.getElementById("smart-lod-btn-label");
        let isCurrentlyOn = btnLod ? btnLod.classList.contains("switch-on") : currentLodActive;
        let targetState = !isCurrentlyOn;

        currentLodActive = targetState;
        updateEfbTabStatusDots({ lodActive: !!targetState });
        isSmartLodToggling = true;
        if (btnLod) {
            if (targetState) {
                btnLod.className = "switch-btn switch-on";
                btnLod.setAttribute("aria-checked", "true");
                if (lblLod) lblLod.textContent = "ON";
                setAxisUiState("tlod", false, false);
                setAxisUiState("olod", false, false);
            } else {
                btnLod.className = "switch-btn switch-off";
                btnLod.setAttribute("aria-checked", "false");
                if (lblLod) lblLod.textContent = "OFF";
                setAxisUiState("tlod", true, false);
                setAxisUiState("olod", true, false);
            }
        }

        setTimeout(function () {
            isSmartLodToggling = false;
        }, 1500);

        sendToggleRequest("/smart_lod/toggle", targetState, function (data) {
            isSmartLodToggling = false;
            isUserInteracting = false;
            if (data && data.enabled !== undefined) {
                currentLodActive = !!data.enabled;
            }
            if (btnLod) {
                btnLod.className = currentLodActive ? "switch-btn switch-on" : "switch-btn switch-off";
                btnLod.setAttribute("aria-checked", currentLodActive ? "true" : "false");
                if (lblLod) lblLod.textContent = currentLodActive ? "ON" : "OFF";
            }
            if (currentLodActive && data) {
                let tFloor = (data.tlod_base !== undefined) ? data.tlod_base : currentTlodFloor;
                let tCruise = (data.tlod_target !== undefined) ? data.tlod_target : currentTlodCruise;
                let tAlt = (data.tlod_altitude !== undefined) ? data.tlod_altitude : currentTlodAlt;
                let oFloor = (data.olod_base !== undefined) ? data.olod_base : currentOlodFloor;
                let oCruise = (data.olod_target !== undefined) ? data.olod_target : currentOlodCruise;
                let oAlt = (data.olod_altitude !== undefined) ? data.olod_altitude : currentOlodAlt;

                currentTlodFloor = tFloor;
                currentTlodCruise = tCruise;
                currentTlodAlt = tAlt;
                currentOlodFloor = oFloor;
                currentOlodCruise = oCruise;
                currentOlodAlt = oAlt;

                if (tlodController) tlodController.updateUI(tFloor, tCruise);
                if (olodController) olodController.updateUI(oFloor, oCruise);
                let tAltInput = document.getElementById("tlod-alt-input");
                if (tAltInput) tAltInput.value = tAlt;
                let oAltInput = document.getElementById("olod-alt-input");
                if (oAltInput) oAltInput.value = oAlt;

                setAxisUiState("tlod", false, false);
                setAxisUiState("olod", false, false);
            } else if (!currentLodActive && data) {
                let nomT = data.nominal_tlod || data.tlod || 100;
                let nomO = data.nominal_olod || data.olod || 100;
                let cruiseT = data.tlod_target !== undefined ? data.tlod_target : Math.min(400, nomT + 50);
                let cruiseO = data.olod_target !== undefined ? data.olod_target : Math.min(300, nomO + 50);
                currentTlodFloor = nomT;
                currentTlodCruise = cruiseT;
                currentOlodFloor = nomO;
                currentOlodCruise = cruiseO;
                if (tlodController) tlodController.updateUI(nomT, cruiseT);
                if (olodController) olodController.updateUI(nomO, cruiseO);
                setAxisUiState("tlod", true, false);
                setAxisUiState("olod", true, false);
            }
            pollTelemetry();
        });
    }
    window.onSmartLodClick = onSmartLodClick;

    function onCloudRecoveryClick(e) {
        if (e) {
            e.preventDefault();
            e.stopPropagation();
        }
        let now = Date.now();
        if (now - lastCloudRecoveryToggleTime < 300) return;
        lastCloudRecoveryToggleTime = now;

        let btnCloud = document.getElementById("cloud-recovery-toggle-btn");
        let lblCloud = document.getElementById("cloud-recovery-btn-label");
        let isCurrentlyOn = btnCloud ? btnCloud.classList.contains("switch-on") : currentCloudRecovery;
        let targetState = !isCurrentlyOn;

        currentCloudRecovery = targetState;
        isCloudRecoveryToggling = true;
        if (btnCloud) {
            if (targetState) {
                btnCloud.className = "switch-btn switch-on";
                btnCloud.setAttribute("aria-checked", "true");
                if (lblCloud) lblCloud.textContent = "ON";
            } else {
                btnCloud.className = "switch-btn switch-off";
                btnCloud.setAttribute("aria-checked", "false");
                if (lblCloud) lblCloud.textContent = "OFF";
            }
        }

        if (targetState) {
            delete stagedGfxValues.clouds;
            if (profileGfxValues && profileGfxValues.clouds !== undefined) {
                liveGfxValues.clouds = Number(profileGfxValues.clouds);
            }
            let liveCloudValEl = document.getElementById("cloud-recovery-live-val");
            if (liveCloudValEl && liveGfxValues.clouds !== undefined) {
                liveCloudValEl.textContent = getQualityLabel(liveGfxValues.clouds).toUpperCase();
            }
            renderPinnedPills();
            syncLiveGfxSelectsFromTelemetry();
        }

        setTimeout(function () {
            isCloudRecoveryToggling = false;
        }, 1500);

        sendToggleRequest("/smart_lod/cloud_recovery", targetState, function (data) {
            isCloudRecoveryToggling = false;
            if (data && data.cloud_recovery !== undefined) {
                currentCloudRecovery = !!data.cloud_recovery;
            } else if (data && data.enabled !== undefined) {
                currentCloudRecovery = !!data.enabled;
            }
            if (btnCloud) {
                btnCloud.className = currentCloudRecovery ? "switch-btn switch-on" : "switch-btn switch-off";
                btnCloud.setAttribute("aria-checked", currentCloudRecovery ? "true" : "false");
                if (lblCloud) lblCloud.textContent = currentCloudRecovery ? "ON" : "OFF";
            }
            if (currentCloudRecovery && data && data.cloud_quality !== undefined) {
                delete stagedGfxValues.clouds;
                liveGfxValues.clouds = Number(data.cloud_quality);
                let liveCloudValEl = document.getElementById("cloud-recovery-live-val");
                if (liveCloudValEl) {
                    liveCloudValEl.textContent = getQualityLabel(liveGfxValues.clouds).toUpperCase();
                }
                renderPinnedPills();
                syncLiveGfxSelectsFromTelemetry();
            }
            pollTelemetry();
        });
    }
    window.onCloudRecoveryClick = onCloudRecoveryClick;

    function onBlackboxClick(e) {
        if (e) {
            e.preventDefault();
            e.stopPropagation();
        }
        if (isBlackboxToggling) return;
        isBlackboxToggling = true;
        abortActiveTelemetryXhr();
        telemetryPollSeq++;
        let btnRec = document.getElementById("blackbox-toggle-btn");
        let lblRec = document.getElementById("rec-btn-label");
        let willStart = !wasRecording;
        wasRecording = willStart;
        if (willStart) {
            if (btnRec) btnRec.className = "msfs-btn btn-rec-stop";
            if (lblRec) lblRec.textContent = pt("stop_mon");
            updateEfbTabStatusDots({ perfState: "emerald" });
            fpsHistory = [];
            drawSparkline();
        } else {
            if (btnRec) btnRec.className = "msfs-btn btn-rec-start";
            if (lblRec) lblRec.textContent = pt("start_mon");
            updateEfbTabStatusDots({ perfState: "" });
        }

        let url = getApiBase() + "/blackbox/toggle";
        let xhr = new XMLHttpRequest();
        xhr.open("POST", url, true);
        xhr.timeout = 45000;
        xhr.onload = function () {
            try {
                let resp = JSON.parse(xhr.responseText || "{}");
                if (typeof resp.recording === "boolean") {
                    wasRecording = resp.recording;
                }
            } catch (_) {}
            isBlackboxToggling = false;
            pollTelemetry(true);
        };
        xhr.onerror = function () { isBlackboxToggling = false; pollTelemetry(true); };
        xhr.ontimeout = function () { isBlackboxToggling = false; pollTelemetry(true); };
        xhr.send();
    }
    window.onBlackboxClick = onBlackboxClick;

    function setupAxis(axis) {
        let maxVal = (axis === "tlod") ? 400 : 300;
        let altInput = document.getElementById(axis + "-alt-input");
        let badge = document.getElementById(axis + "-mode-badge");

        let controller = new DualSliderController(
            axis,
            maxVal,
            function () {
                return (axis === "tlod")
                    ? { floor: currentTlodFloor, cruise: currentTlodCruise }
                    : { floor: currentOlodFloor, cruise: currentOlodCruise };
            },
            function (f, c) {
                if (axis === "tlod") {
                    currentTlodFloor = f;
                    currentTlodCruise = c;
                } else {
                    currentOlodFloor = f;
                    currentOlodCruise = c;
                }
            },
            function (directVal) {
                if (currentIsExtAutoFps) return;
                if (currentLodActive) {
                    disengageSmartLodFromManualAction(true);
                }
                setAxisUiState(axis, true, false);
                queueAxisConfigUpdate(axis, directVal);
            }
        );

        if (axis === "tlod") tlodController = controller;
        else olodController = controller;

        let btnAltDown = document.getElementById(axis + "-alt-down");
        let btnAltUp = document.getElementById(axis + "-alt-up");

        function adjustAlt(delta) {
            if (currentIsExtAutoFps) return;
            if (currentLodActive) {
                disengageSmartLodFromManualAction();
            }
            let currentVal = (axis === "tlod") ? currentTlodAlt : currentOlodAlt;
            let nextVal = Math.max(500, Math.min(45000, currentVal + delta));
            if (axis === "tlod") currentTlodAlt = nextVal;
            else currentOlodAlt = nextVal;
            if (altInput) altInput.value = nextVal;
            setAxisUiState(axis, true, false);
            queueAxisConfigUpdate(axis);
        }

        if (btnAltDown) {
            btnAltDown.addEventListener("click", function (e) {
                e.preventDefault();
                e.stopPropagation();
                if (currentIsExtAutoFps) return;
                let step = e.shiftKey ? 500 : 100;
                adjustAlt(-step);
            });
        }

        if (btnAltUp) {
            btnAltUp.addEventListener("click", function (e) {
                e.preventDefault();
                e.stopPropagation();
                if (currentIsExtAutoFps) return;
                let step = e.shiftKey ? 500 : 100;
                adjustAlt(step);
            });
        }

        if (altInput) {
            altInput.addEventListener("change", function () {
                if (currentIsExtAutoFps) return;
                if (currentLodActive) {
                    disengageSmartLodFromManualAction();
                }
                let num = Math.max(500, Math.min(45000, parseInt(altInput.value, 10) || 5000));
                altInput.value = num;
                if (axis === "tlod") currentTlodAlt = num;
                else currentOlodAlt = num;
                setAxisUiState(axis, true, false);
                queueAxisConfigUpdate(axis);
            });
        }

        if (badge) {
            badge.addEventListener("click", function () {
                if (!currentLodActive) {
                    resetToProfile(axis);
                }
            });
        }
    }

    // CoherentGT & Webview resilient contextual tooltip controller + global popover purge
    let _scxTipTimerRef = null;
    let _scxTipActiveTarget = null;

    function hideAllPopovers() {
        if (_scxTipTimerRef) {
            clearTimeout(_scxTipTimerRef);
            _scxTipTimerRef = null;
        }
        _scxTipActiveTarget = null;
        let tipEl = document.getElementById("scx-custom-tooltip");
        if (tipEl) {
            tipEl.className = "scx-custom-tooltip hidden";
            tipEl.textContent = "";
        }
        activePopoverHoverKey = "";
        activePopoverClickKey = "";
        applyMetarPopoverUI();
    }
    window.sceneryxHideAllPopovers = hideAllPopovers;

    function initCustomTooltip() {
        let tipEl = document.getElementById("scx-custom-tooltip");
        if (!tipEl) return;

        function isMsfsShellNode(el) {
            if (!el) return true;
            if (el.id === "SceneryX_Remote") return true;
            let tag = (el.tagName || "").toUpperCase();
            if (tag === "INGAME-UI" || tag === "INGAME-UI-HEADER" || tag === "INGAMEPANEL-SCENERYX") return true;
            if (el.closest && el.closest("ingame-ui-header")) return true;
            return false;
        }

        function findTitledElement(el) {
            while (el && el !== document && el !== document.body) {
                if (isMsfsShellNode(el)) {
                    break;
                }
                if (el.getAttribute) {
                    let scxTip = el.getAttribute("data-scx-tip");
                    let nativeTitle = el.getAttribute("title");
                    if (nativeTitle) {
                        if (nativeTitle !== "null" && nativeTitle !== "undefined" && nativeTitle !== "SCENERY X") {
                            el.setAttribute("data-scx-tip", nativeTitle);
                            scxTip = nativeTitle;
                        }
                        el.removeAttribute("title");
                    }
                    if (scxTip && scxTip !== "null" && scxTip !== "undefined") {
                        return el;
                    }
                }
                el = el.parentElement;
            }
            return null;
        }

        function positionTip(clientX, clientY) {
            let vw = window.innerWidth || document.documentElement.clientWidth || 500;
            let vh = window.innerHeight || document.documentElement.clientHeight || 500;
            let rect = tipEl.getBoundingClientRect();
            let tw = rect.width || 180;
            let th = rect.height || 28;
            let left = clientX + 10;
            let top = clientY + 16;
            if (left + tw + 8 > vw) {
                left = Math.max(6, vw - tw - 8);
            }
            if (top + th + 8 > vh) {
                top = Math.max(6, clientY - th - 8);
            }
            tipEl.style.left = left + "px";
            tipEl.style.top = top + "px";
        }

        function clearTipOnly() {
            if (_scxTipTimerRef) { clearTimeout(_scxTipTimerRef); _scxTipTimerRef = null; }
            _scxTipActiveTarget = null;
            tipEl.className = "scx-custom-tooltip hidden";
            tipEl.textContent = "";
        }

        document.addEventListener("mouseover", function (e) {
            if (!isConnected) {
                clearTipOnly();
                return;
            }
            let target = findTitledElement(e.target);
            if (!target) {
                clearTipOnly();
                return;
            }
            if (target === _scxTipActiveTarget) return;
            _scxTipActiveTarget = target;
            if (_scxTipTimerRef) clearTimeout(_scxTipTimerRef);
            let cx = e.clientX;
            let cy = e.clientY;
            _scxTipTimerRef = setTimeout(function () {
                if (!isConnected || !_scxTipActiveTarget || isMsfsShellNode(_scxTipActiveTarget)) {
                    clearTipOnly();
                    return;
                }
                let text = _scxTipActiveTarget.getAttribute("data-scx-tip") || _scxTipActiveTarget.getAttribute("title");
                if (_scxTipActiveTarget.getAttribute("title") && !isMsfsShellNode(_scxTipActiveTarget)) {
                    _scxTipActiveTarget.setAttribute("data-scx-tip", _scxTipActiveTarget.getAttribute("title"));
                    _scxTipActiveTarget.removeAttribute("title");
                }
                if (!text || text === "null" || text === "undefined" || text === "SCENERY X") return;
                tipEl.textContent = sanitizeCoherentText(text);
                tipEl.className = "scx-custom-tooltip";
                positionTip(cx, cy);
            }, 320);
        });

        document.addEventListener("mousemove", function (e) {
            if (_scxTipActiveTarget && tipEl.className.indexOf("hidden") === -1) {
                positionTip(e.clientX, e.clientY);
            }
        });

        document.addEventListener("mousedown", function () {
            clearTipOnly();
        });

        document.addEventListener("click", function (e) {
            clearTipOnly();
            let t = e && e.target;
            if (t && t.closest && (t.closest("button") || t.closest("a"))) {
                if (!t.closest(".is-wx-pill") && !t.closest(".is-info-pill")) {
                    hideAllPopovers();
                }
            }
        });

        document.addEventListener("mouseleave", function () {
            hideAllPopovers();
        });

        let connEl = document.getElementById("connected-view");
        if (connEl && typeof connEl.addEventListener === "function") {
            connEl.addEventListener("mouseleave", function () {
                hideAllPopovers();
            });
        }

        window.addEventListener("blur", function () {
            hideAllPopovers();
        });
    }

    function init() {
        let discView = document.getElementById("disconnected-view");
        let connView = document.getElementById("connected-view");
        if (!discView || !connView) {
            setTimeout(init, 100);
            return;
        }

        window.addEventListener("mouseup", function () {
            if (isSliderDragging) {
                isSliderDragging = false;
                markUserInteracting();
            }
        });
        window.addEventListener("touchend", function () {
            if (isSliderDragging) {
                isSliderDragging = false;
                markUserInteracting();
            }
        });
        if (isDesktopPreview()) {
            window.addEventListener("resize", function () {
                lastNotifiedHeight = 0;
                notifyHeight();
            });
        }

        let btnLod = document.getElementById("smart-lod-toggle-btn");
        if (btnLod) {
            btnLod.onclick = null;
            btnLod.addEventListener("click", onSmartLodClick);
        }

        let btnCloud = document.getElementById("cloud-recovery-toggle-btn");
        if (btnCloud) {
            btnCloud.onclick = null;
            btnCloud.addEventListener("click", onCloudRecoveryClick);
        }

        let btnRec = document.getElementById("blackbox-toggle-btn");
        if (btnRec) {
            btnRec.onclick = null;
            btnRec.addEventListener("click", onBlackboxClick);
        }

        document.addEventListener("click", function (e) {
            let el = e.target;
            while (el && el !== document && el !== document.body) {
                if (el.id === "smart-lod-toggle-btn") {
                    onSmartLodClick(e);
                    return;
                }
                if (el.id === "cloud-recovery-toggle-btn") {
                    onCloudRecoveryClick(e);
                    return;
                }
                el = el.parentElement;
            }
        });

        syncTextSizeWithMode();
        loadActiveEfbTabFromStorage();
        setActiveEfbTab(activeEfbTab, { skipPersist: true, skipNotify: true, skipFit: true });
        applyPanelLanguage();
        initCustomTooltip();
        window.addEventListener("message", function (e) {
            if (e && e.data && e.data.type === "SCENERYX_SET_LANGUAGE" && e.data.language) {
                applyPanelLanguage(e.data.language);
                setTimeout(notifyHeight, 30);
            }
        });
        drawSparkline();

        setupAxis("tlod");
        setupAxis("olod");

        document.addEventListener("visibilitychange", function () {
            if (!document.hidden) {
                pollTelemetry(true);
            }
        });
        window.addEventListener("focus", function () {
            pollTelemetry(true);
        });

        pollTelemetry(true);
        setInterval(function () {
            try {
                pollTelemetry(false);
            } catch (e) {
                isPollingTelemetry = false;
                pollStartTs = 0;
            }
        }, POLL_INTERVAL_MS);
        pollAndPushGsxLvars();
        setInterval(pollAndPushGsxLvars, 1500);
        setTimeout(notifyHeight, 60);
    }

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", init);
    } else {
        init();
    }
})();
