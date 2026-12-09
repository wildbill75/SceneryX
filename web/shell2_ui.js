/**
 * SceneryX 2.0 - Shell 2.0 UI Orchestrator (Avionics Flat Matte 2.0)
 * Pure extension layer: coordinates Slim Top Bar (52px), Left Activity Rail (68px),
 * 1-Click Map Filter Chips, Unified Floating Hubs (Performance Suite & Library),
 * 1-Click Floating Airport Inspector, and 2-Column Categorized Settings
 * while keeping 100% of existing app.js IDs, state, and Python backend APIs intact.
 */
(function () {
    'use strict';

    // -------------------------------------------------------------------------
    // 1. KEYBOARD SHORTCUTS (Ctrl+K Global Search, Esc closes filter popover)
    // -------------------------------------------------------------------------
    document.addEventListener('keydown', function (e) {
        if ((e.ctrlKey || e.metaKey) && (e.key === 'k' || e.key === 'K')) {
            e.preventDefault();
            const searchEl = document.getElementById('search-input');
            if (searchEl) {
                searchEl.focus();
                searchEl.select();
            }
        } else if (e.key === 'Escape') {
            const ctx = document.getElementById('sx-airport-context-menu');
            if (ctx && !ctx.classList.contains('hidden')) {
                ctx.classList.add('hidden');
                return;
            }
            const pop = document.getElementById('sx-map-filter-popover');
            if (pop && !pop.classList.contains('hidden')) {
                pop.classList.add('hidden');
            }
        }
    });

    // Close +More filter popover and right-click context menu when clicking outside
    document.addEventListener('click', function (e) {
        const ctx = document.getElementById('sx-airport-context-menu');
        if (ctx && !ctx.classList.contains('hidden') && !ctx.contains(e.target)) {
            ctx.classList.add('hidden');
        }
        const pop = document.getElementById('sx-map-filter-popover');
        const bar = document.getElementById('sx-map-filter-bar');
        if (!pop || pop.classList.contains('hidden')) return;
        if (pop.contains(e.target) || (bar && bar.contains(e.target))) return;
        pop.classList.add('hidden');
    });

    // -------------------------------------------------------------------------
    // 2. UNIFIED 2D LEAFLET + 3D GLOBE ZOOM HELPER
    // -------------------------------------------------------------------------
    window.sxShell2ZoomMap = function (delta) {
        try {
            const globeEl = document.getElementById('globe-container');
            const isGlobe = globeEl && !globeEl.classList.contains('hidden');
            if (isGlobe && typeof window.globeZoomStep === 'function') {
                window.globeZoomStep(delta > 0 ? 0.25 : -0.25);
                return;
            }
            if (typeof map !== 'undefined' && map && typeof map.zoomIn === 'function') {
                if (delta > 0) map.zoomIn();
                else map.zoomOut();
            }
        } catch (err) {
            console.warn('[Shell2] zoom error:', err);
        }
    };

    // -------------------------------------------------------------------------
    // 3. LEFT RAIL NAVIGATION & ACTIVE STATE SYNC
    // -------------------------------------------------------------------------
    function isElVisible(id) {
        const el = document.getElementById(id);
        if (!el) return false;
        return !el.classList.contains('hidden') && el.style.display !== 'none';
    }

    window.sxShell2FocusMap = function (event) {
        if (event && typeof event.stopPropagation === 'function') event.stopPropagation();
        // Close non-map floating hub modals to return cleanly to the global map
        const hubIds = [
            'sx-perf-hub-modal',
            'sx-library-hub-modal',
            'pilot-hub-modal',
            'float-win-hangar',
            'settings-modal',
            'float-win-smart-lod',
            'float-win-graphics',
            'float-win-my-rig',
            'float-win-telemetry',
            'float-win-scenery-audit',
            'conflict-resolution-modal',
            'export-modal',
            'dormant-sceneries-modal'
        ];
        hubIds.forEach(function (id) {
            const el = document.getElementById(id);
            if (!el || el.classList.contains('hidden')) return;
            if (id === 'pilot-hub-modal' && typeof window.closePilotHubModal === 'function') {
                window.closePilotHubModal();
            } else if (id === 'settings-modal' && typeof window.closeSettingsModal === 'function') {
                window.closeSettingsModal();
            } else if (id === 'float-win-hangar' && typeof window.closeFloatingWindow === 'function') {
                window.closeFloatingWindow('hangar');
            } else {
                el.classList.add('hidden');
            }
        });
        window.sxShell2SyncRailAndStatus();
    };

    window.sxShell2TogglePilotHub = function (event) {
        if (event && typeof event.stopPropagation === 'function') event.stopPropagation();
        if (window.IS_LITE) {
            if (!(window.onboardingTour && window.onboardingTour.isOpen) && typeof showUnlockProModal === 'function') {
                showUnlockProModal('pilot_hub');
            }
            return;
        }
        const el = document.getElementById('pilot-hub-modal');
        const isOpen = el && !el.classList.contains('hidden') && el.style.display !== 'none';
        if (isOpen) {
            if (typeof window.closePilotHubModal === 'function') window.closePilotHubModal(event);
        } else {
            closeCompetingWorkspaces('pilot-hub-modal');
            if (typeof window.openPilotHubModal === 'function') window.openPilotHubModal(event);
        }
        window.sxShell2SyncRailAndStatus();
    };

    window.sxShell2ToggleSettings = function (event) {
        if (event && typeof event.stopPropagation === 'function') event.stopPropagation();
        const el = document.getElementById('settings-modal');
        const isOpen = el && !el.classList.contains('hidden') && el.style.display !== 'none';
        if (isOpen) {
            if (typeof window.closeSettingsModal === 'function') window.closeSettingsModal();
        } else {
            if (typeof window.openSettingsModal === 'function') window.openSettingsModal();
        }
        window.sxShell2SyncRailAndStatus();
    };

    window.sxShell2OpenPerfHub = function (event, initialTab) {
        if (event && typeof event.stopPropagation === 'function') event.stopPropagation();
        if (typeof window.toggleUnifiedPerfHub === 'function') {
            window.toggleUnifiedPerfHub(initialTab || null, event);
            window.sxShell2SyncRailAndStatus();
            return;
        }
        if (typeof window.toggleFloatingWindow === 'function') {
            window.toggleFloatingWindow(initialTab || 'smart_lod', event);
        }
        window.sxShell2SyncRailAndStatus();
    };

    window.sxShell2OpenLibraryHub = function (event, initialTab) {
        if (event && typeof event.stopPropagation === 'function') event.stopPropagation();
        if (typeof window.toggleUnifiedLibraryHub === 'function') {
            window.toggleUnifiedLibraryHub(initialTab || null, event);
            window.sxShell2SyncRailAndStatus();
            return;
        }
        if (initialTab === 'conflicts' && typeof window.openConflictModal === 'function') {
            window.openConflictModal();
        } else if (typeof window.openSceneryAuditModal === 'function') {
            window.openSceneryAuditModal('FREEWARE');
        }
        window.sxShell2SyncRailAndStatus();
    };

    window.sxShell2SyncRailAndStatus = function () {
        const dispatchOpen = isElVisible('float-win-dispatch');
        const pilotOpen = isElVisible('pilot-hub-modal');
        const hangarOpen = isElVisible('float-win-hangar');
        const perfOpen = isElVisible('sx-perf-hub-modal') || isElVisible('float-win-smart-lod') || isElVisible('float-win-graphics') || isElVisible('float-win-my-rig') || isElVisible('float-win-telemetry');
        const libOpen = isElVisible('sx-library-hub-modal') || isElVisible('float-win-scenery-audit') || isElVisible('conflict-resolution-modal') || isElVisible('export-modal') || isElVisible('dormant-sceneries-modal');
        const settingsOpen = isElVisible('settings-modal');
        const anyMajorOpen = pilotOpen || hangarOpen || perfOpen || libOpen || settingsOpen;

        const setRail = function (id, active) {
            const el = document.getElementById(id);
            if (el) el.classList.toggle('is-active', !!active);
        };
        setRail('sx-rail-map', !anyMajorOpen);
        setRail('sx-rail-dispatch', dispatchOpen);
        setRail('btn-pilot-hub', pilotOpen);
        setRail('sx-rail-hangar', hangarOpen);
        setRail('sx-rail-perf', perfOpen);
        setRail('sx-rail-library', libOpen);
        setRail('btn-footer-settings', settingsOpen);

        // Sync live conflict badge on Library rail button & Library Hub Conflicts tab
        const cPill = document.getElementById('conflict-nav-pill');
        const cCountEl = document.getElementById('conflict-nav-counter');
        const railBadge = document.getElementById('sx-rail-badge-conflicts');
        const libTabBadge = document.getElementById('sx-lib-tab-conflicts-count');
        const countVal = cCountEl ? (parseInt(cCountEl.textContent || '0', 10) || 0) : 0;
        const cVisible = countVal > 0 && cPill && !cPill.classList.contains('hidden');
        if (railBadge) {
            railBadge.textContent = String(countVal);
            railBadge.classList.toggle('hidden', !cVisible);
        }
        if (libTabBadge) {
            libTabBadge.textContent = String(countVal);
            libTabBadge.classList.toggle('hidden', countVal <= 0);
        }

        // Sync live Smart LOD green dot on Perf rail button & Perf Hub tab
        const perfDot = document.getElementById('sx-rail-dot-perf');
        const perfTabDot = document.getElementById('sx-perf-tab-lod-dot');
        const lodToggle = document.getElementById('smart-lod-main-toggle');
        const lodOn = !!(lodToggle && (lodToggle.classList.contains('switch-on') || /ON|ACTIVE/i.test(lodToggle.textContent || '')));
        if (perfDot) perfDot.classList.toggle('hidden', !lodOn);
        if (perfTabDot) perfTabDot.classList.toggle('hidden', !lodOn);

        // Sync live Dispatch / Isolation dot & Top Bar Isolation pill
        const dispDot = document.getElementById('sx-rail-dot-dispatch');
        const isoPill = document.getElementById('sx-topbar-isolation-pill');
        const isoText = document.getElementById('sx-topbar-isolation-text');
        const restoreBtn = document.getElementById('dispatch-hud-restore-btn');
        const isoActive = !!(restoreBtn && !restoreBtn.classList.contains('hidden'));
        const rotWidget = document.getElementById('scx-floating-rotation-widget');
        const rotActive = !!(isoActive || (rotWidget && !rotWidget.classList.contains('hidden')));

        if (dispDot) dispDot.classList.toggle('hidden', !!window.IS_LITE || !rotActive);
        if (isoPill && isoText) {
            const showIso = !window.IS_LITE && isoActive;
            isoPill.classList.toggle('hidden', !showIso);
            isoPill.classList.toggle('flex', showIso);
            if (showIso) {
                const statusEl = document.getElementById('dispatch-isolation-status-text');
                const txt = statusEl ? (statusEl.textContent || '').trim() : '';
                const m = txt.match(/(\d+)\s*kept/i);
                isoText.textContent = m ? `ISOLATED: ${m[1]} KEPT` : 'ISOLATION ACTIVE';
            }
        }
    };

    window.sxShell2ApplyLiteUI = function () {
        const isLite = !!window.IS_LITE;
        const sxT = function (k, fb) { return (typeof t === 'function') ? t(k, fb) : fb; };

        const badge = document.getElementById('sx-topbar-edition-badge');
        if (badge) {
            const rawVer = String(badge.getAttribute('data-version') || badge.title || badge.textContent || '');
            const semverMatch = rawVer.match(/(\d+\.\d+\.\d+)/);
            const semver = semverMatch ? semverMatch[1] : '2.0.1';
            const edPrefix = isLite ? 'LITE' : 'PRO';
            badge.textContent = `${edPrefix} ${semver}`;
            badge.title = `SceneryX ${edPrefix}_${semver}`;
        }

        const upgBtn = document.getElementById('sx-topbar-lite-upgrade-btn');
        if (upgBtn) {
            upgBtn.classList.toggle('hidden', !isLite);
            upgBtn.classList.toggle('inline-flex', isLite);
        }

        // Left rail Pro modules (Dispatch, Pilot Hub, Hangar, Perf): clean muted look + subtle PRO pill
        const proRailIds = ['sx-rail-dispatch', 'btn-pilot-hub', 'sx-rail-hangar', 'sx-rail-perf'];
        const availSuffix = sxT('lite.rail_avail_pro', 'Available in SceneryX Pro 2.0');
        proRailIds.forEach(function (id) {
            const btn = document.getElementById(id);
            if (!btn) return;
            btn.classList.toggle('is-lite-pro', isLite);
            let pill = btn.querySelector('.sx-rail-pro-pill');
            if (isLite) {
                if (!pill) {
                    pill = document.createElement('span');
                    pill.className = 'sx-rail-pro-pill';
                    pill.textContent = 'PRO';
                    btn.appendChild(pill);
                }
                const i18nTipKey = btn.getAttribute('data-i18n-title');
                const baseTip = i18nTipKey ? sxT(i18nTipKey, btn.dataset.sxBaseTitle || btn.title || '') : (btn.dataset.sxBaseTitle || btn.title || '');
                if (!btn.dataset.sxBaseTitle && baseTip) btn.dataset.sxBaseTitle = baseTip;
                btn.title = baseTip ? `${baseTip} | ${availSuffix}` : availSuffix;
            } else {
                if (pill) pill.remove();
                const i18nTipKey = btn.getAttribute('data-i18n-title');
                if (i18nTipKey) {
                    btn.title = sxT(i18nTipKey, btn.dataset.sxBaseTitle || btn.title || '');
                } else if (btn.dataset.sxBaseTitle) {
                    btn.title = btn.dataset.sxBaseTitle;
                }
            }
        });

        // Hide Dispatch footer in Airport Inspector & Dispatch shortcuts in map right-click menu in Lite (zero dead buttons)
        const inspFooter = document.getElementById('sx-inspector-dispatch-footer');
        if (inspFooter) {
            inspFooter.classList.toggle('hidden', isLite);
            inspFooter.classList.toggle('flex', !isLite);
        }
        document.querySelectorAll('.sx-lite-hide-pro').forEach(function (el) {
            el.classList.toggle('hidden', isLite);
        });
    };

    // -------------------------------------------------------------------------
    // 4. TOP-LEFT 1-CLICK FILTER CHIP BAR & MULTI-SELECT ADVANCED FILTERS
    // -------------------------------------------------------------------------
    const REGION_LABELS = {
        weurope: 'Western Europe',
        eeurope: 'Eastern Europe',
        namerica: 'North America',
        camerica_caribbean: 'Central America & Caribbean',
        samerica: 'South America',
        asia: 'Asia',
        middleeast: 'Middle East',
        nafrica: 'North Africa',
        ssafrica: 'Sub-Saharan Africa',
        oceania: 'Oceania',
        pacific: 'Pacific Ocean'
    };

    function getBridgeState() {
        if (window.sxFilterBridge && typeof window.sxFilterBridge.getState === 'function') {
            return window.sxFilterBridge.getState();
        }
        return {
            pricing: ['Payware', 'Freeware / Flightsim.to', 'Asobo'],
            sources: ['Community', 'Marketplace', 'Official'],
            types: ['International', 'Regional', 'General Aviation', 'Heli / Water'],
            regions: [],
            gsx: 'all',
            minRating: 0,
            allPricing: ['Payware', 'Freeware / Flightsim.to', 'Asobo', 'Default'],
            defaultPricing: ['Payware', 'Freeware / Flightsim.to', 'Asobo'],
            allSources: ['Community', 'Marketplace', 'Official'],
            allTypes: ['International', 'Regional', 'General Aviation', 'Heli / Water'],
            allRegions: Object.keys(REGION_LABELS)
        };
    }

    function isSameSetValues(arrA, arrB) {
        if (!Array.isArray(arrA) || !Array.isArray(arrB)) return false;
        if (arrA.length !== arrB.length) return false;
        const s = new Set(arrA);
        return arrB.every(function (v) { return s.has(v); });
    }

    window.sxShell2ClickPricing = function (key, event) {
        if (event && typeof event.stopPropagation === 'function') event.stopPropagation();
        if (!window.sxFilterBridge) return;
        const st = getBridgeState();
        const isAdditive = !!(event && (event.shiftKey || event.ctrlKey || event.metaKey));

        if (key === 'all') {
            window.sxFilterBridge.setPricing(st.allPricing);
            window.sxShell2SyncFilterChips();
            return;
        }

        if (isAdditive) {
            const next = new Set(st.pricing);
            if (next.has(key)) {
                next.delete(key);
                if (next.size === 0) {
                    window.sxFilterBridge.setPricing(st.defaultPricing);
                } else {
                    window.sxFilterBridge.setPricing(Array.from(next));
                }
            } else {
                next.add(key);
                window.sxFilterBridge.setPricing(Array.from(next));
            }
        } else {
            if (st.pricing.length === 1 && st.pricing[0] === key) {
                window.sxFilterBridge.setPricing(st.defaultPricing);
            } else {
                window.sxFilterBridge.setPricing([key]);
            }
        }
        window.sxShell2SyncFilterChips();
    };

    window.sxShell2ToggleFilterPopover = function (event) {
        if (event && typeof event.stopPropagation === 'function') event.stopPropagation();
        const pop = document.getElementById('sx-map-filter-popover');
        if (!pop) return;
        const willShow = pop.classList.contains('hidden');
        pop.classList.toggle('hidden', !willShow);
        if (!willShow) {
            const regMenu = document.getElementById('sx-region-dropdown-menu');
            const regChev = document.getElementById('sx-region-dropdown-chevron');
            if (regMenu) regMenu.classList.add('hidden');
            if (regChev) regChev.style.transform = 'rotate(0deg)';
        }
        window.sxShell2SyncFilterChips();
    };

    window.sxShell2ToggleRegionMenu = function (event) {
        if (event && typeof event.stopPropagation === 'function') event.stopPropagation();
        const menu = document.getElementById('sx-region-dropdown-menu');
        const chev = document.getElementById('sx-region-dropdown-chevron');
        if (!menu) return;
        const willOpen = menu.classList.contains('hidden');
        menu.classList.toggle('hidden', !willOpen);
        if (chev) chev.style.transform = willOpen ? 'rotate(180deg)' : 'rotate(0deg)';
        window.sxShell2SyncFilterChips();
    };

    window.sxShell2ToggleRegionCheck = function (regionKey, event) {
        if (event && typeof event.stopPropagation === 'function') event.stopPropagation();
        if (!window.sxFilterBridge) return;
        if (regionKey === 'all') {
            window.sxFilterBridge.toggleRegion('all', false);
        } else {
            // Checkboxes always add/remove cumulatively so user can tick multiple regions in 1 click
            window.sxFilterBridge.toggleRegion(regionKey, true);
        }
        window.sxShell2SyncFilterChips();
    };

    window.sxShell2ClickType = function (key, event) {
        if (event && typeof event.stopPropagation === 'function') event.stopPropagation();
        if (!window.sxFilterBridge) return;
        const st = getBridgeState();
        const isAdditive = !!(event && (event.shiftKey || event.ctrlKey || event.metaKey));
        const allSelected = st.types.length === st.allTypes.length;

        if (key === 'all') {
            window.sxFilterBridge.setTypes(st.allTypes);
            window.sxShell2SyncFilterChips();
            return;
        }
        if (isAdditive) {
            if (allSelected) {
                window.sxFilterBridge.setTypes([key]);
            } else {
                const next = new Set(st.types);
                if (next.has(key)) {
                    next.delete(key);
                    window.sxFilterBridge.setTypes(next.size === 0 ? st.allTypes : Array.from(next));
                } else {
                    next.add(key);
                    window.sxFilterBridge.setTypes(Array.from(next));
                }
            }
        } else {
            if (st.types.length === 1 && st.types[0] === key) {
                window.sxFilterBridge.setTypes(st.allTypes);
            } else {
                window.sxFilterBridge.setTypes([key]);
            }
        }
        window.sxShell2SyncFilterChips();
    };

    window.sxShell2ClickSource = function (key, event) {
        if (event && typeof event.stopPropagation === 'function') event.stopPropagation();
        if (!window.sxFilterBridge) return;
        const st = getBridgeState();
        const isAdditive = !!(event && (event.shiftKey || event.ctrlKey || event.metaKey));
        const allSelected = st.sources.length === st.allSources.length;

        if (key === 'all') {
            window.sxFilterBridge.setSources(st.allSources);
            window.sxShell2SyncFilterChips();
            return;
        }
        if (isAdditive) {
            if (allSelected) {
                window.sxFilterBridge.setSources([key]);
            } else {
                const next = new Set(st.sources);
                if (next.has(key)) {
                    next.delete(key);
                    window.sxFilterBridge.setSources(next.size === 0 ? st.allSources : Array.from(next));
                } else {
                    next.add(key);
                    window.sxFilterBridge.setSources(Array.from(next));
                }
            }
        } else {
            if (st.sources.length === 1 && st.sources[0] === key) {
                window.sxFilterBridge.setSources(st.allSources);
            } else {
                window.sxFilterBridge.setSources([key]);
            }
        }
        window.sxShell2SyncFilterChips();
    };

    window.sxShell2ToggleGsxChip = function (event) {
        if (event && typeof event.stopPropagation === 'function') event.stopPropagation();
        if (!window.sxFilterBridge) return;
        const st = getBridgeState();
        window.sxFilterBridge.setGsx(st.gsx === 'with' ? 'all' : 'with');
        window.sxShell2SyncFilterChips();
    };

    window.sxShell2ClickGsx = function (val, event) {
        if (event && typeof event.stopPropagation === 'function') event.stopPropagation();
        if (!window.sxFilterBridge) return;
        const st = getBridgeState();
        const next = (val !== 'all' && st.gsx === val) ? 'all' : val;
        window.sxFilterBridge.setGsx(next);
        window.sxShell2SyncFilterChips();
    };

    window.sxShell2ClickRating = function (val, event) {
        if (event && typeof event.stopPropagation === 'function') event.stopPropagation();
        if (!window.sxFilterBridge) return;
        const st = getBridgeState();
        const num = Number(val) || 0;
        const next = (num > 0 && st.minRating === num) ? 0 : num;
        window.sxFilterBridge.setMinRating(next);
        window.sxShell2SyncFilterChips();
    };

    window.sxShell2ResetFilters = function (event) {
        if (event && typeof event.stopPropagation === 'function') event.stopPropagation();
        if (window.sxFilterBridge && typeof window.sxFilterBridge.resetAll === 'function') {
            window.sxFilterBridge.resetAll();
        } else if (typeof window.resetAllFiltersToDefault === 'function') {
            window.resetAllFiltersToDefault();
        }
        window.sxShell2SyncFilterChips();
    };

    window.sxShell2SyncFilterChips = function () {
        const st = getBridgeState();
        const pSet = new Set(st.pricing);
        const allPricingOn = (pSet.size === st.allPricing.length);
        const isDefaultPricing = isSameSetValues(st.pricing, st.defaultPricing);

        // 1. Pricing Chips: active chips ALWAYS highlight in blue (#0284C7)
        const cAll = document.getElementById('sx-chip-pricing-all');
        const cPay = document.getElementById('sx-chip-pricing-payware');
        const cFree = document.getElementById('sx-chip-pricing-freeware');
        const cAsobo = document.getElementById('sx-chip-pricing-asobo');
        const cDef = document.getElementById('sx-chip-pricing-default');
        const cGsx = document.getElementById('sx-chip-gsx-with');
        const cMore = document.getElementById('sx-chip-more-btn');
        const cMoreLbl = document.getElementById('sx-chip-more-label');
        const cReset = document.getElementById('sx-chip-reset-btn');

        if (cAll) cAll.classList.toggle('is-active', allPricingOn);
        if (cPay) cPay.classList.toggle('is-active', pSet.has('Payware'));
        if (cFree) cFree.classList.toggle('is-active', pSet.has('Freeware / Flightsim.to') || pSet.has('Freeware'));
        if (cAsobo) cAsobo.classList.toggle('is-active', pSet.has('Asobo'));
        if (cDef) cDef.classList.toggle('is-active', pSet.has('Default'));

        // Live counts in tooltips from hidden stat elements
        const nTot = (document.getElementById('stat-total') || {}).textContent || '';
        const nPay = (document.getElementById('stat-payware') || {}).textContent || '';
        const nFree = (document.getElementById('stat-freeware') || {}).textContent || '';
        const nAsobo = (document.getElementById('stat-asobo') || {}).textContent || '';
        const nDef = (document.getElementById('stat-default') || {}).textContent || '';
        if (cAll && nTot) cAll.title = `All airports (${nTot}) including Default MSFS`;
        if (cPay && nPay) cPay.title = `Payware (${nPay}) | Click to isolate, Shift+Click to combine, Right-click to audit`;
        if (cFree && nFree) cFree.title = `Freeware (${nFree}) | Click to isolate, Shift+Click to combine, Right-click to audit`;
        if (cAsobo && nAsobo) cAsobo.title = `Asobo (${nAsobo}) | Click to isolate, Shift+Click to combine`;
        if (cDef && nDef) cDef.title = `Default MSFS (${nDef}) | Click to isolate, Shift+Click to combine`;

        // 2. GSX Chip + Popover GSX Chips
        if (cGsx) cGsx.classList.toggle('is-active', st.gsx === 'with');
        document.querySelectorAll('#sx-map-filter-popover [data-sx-gsx]').forEach(function (btn) {
            btn.classList.toggle('is-active', btn.getAttribute('data-sx-gsx') === st.gsx);
        });

        // 3. Multi-Select Checkable Regions Dropdown
        const sxT = function (k, fb) { return (typeof t === 'function') ? t(k, fb) : fb; };
        const REGION_I18N_KEYS = {
            weurope: 's2.region_weurope',
            eeurope: 's2.region_eeurope',
            namerica: 's2.region_namerica',
            camerica_caribbean: 's2.region_camerica',
            samerica: 's2.region_samerica',
            asia: 's2.region_asia',
            middleeast: 's2.region_middleeast',
            nafrica: 's2.region_nafrica',
            ssafrica: 's2.region_ssafrica',
            oceania: 's2.region_oceania',
            pacific: 's2.region_pacific'
        };
        const getRegName = function (rk) {
            return REGION_I18N_KEYS[rk] ? sxT(REGION_I18N_KEYS[rk], REGION_LABELS[rk] || rk) : (REGION_LABELS[rk] || rk);
        };
        const rSet = new Set(st.regions);
        const isGlobalRegions = (rSet.size === 0 || rSet.size === st.allRegions.length);
        const regLbl = document.getElementById('sx-region-dropdown-label');
        const regCountEl = document.getElementById('sx-region-selected-count');
        const regBtn = document.getElementById('sx-region-dropdown-btn');

        if (regLbl) {
            if (isGlobalRegions) {
                regLbl.textContent = sxT('s2.region_all', 'Global (All Regions)');
            } else if (rSet.size === 1) {
                const onlyKey = st.regions[0];
                regLbl.textContent = getRegName(onlyKey);
            } else {
                const firstKey = st.regions[0];
                const firstName = getRegName(firstKey);
                regLbl.textContent = sxT('s2.region_plus_more', '{first} + {count} more')
                    .replace('{first}', firstName)
                    .replace('{count}', String(rSet.size - 1));
            }
        }
        if (regCountEl) {
            regCountEl.classList.toggle('hidden', isGlobalRegions);
            if (!isGlobalRegions) {
                regCountEl.textContent = sxT('s2.region_selected_count', '{count} selected').replace('{count}', String(rSet.size));
            }
        }
        if (regBtn) {
            regBtn.style.borderColor = isGlobalRegions ? '#263244' : '#0284C7';
        }
        document.querySelectorAll('#sx-region-dropdown-menu [data-sx-region]').forEach(function (row) {
            const rk = row.getAttribute('data-sx-region');
            const checked = (rk === 'all') ? isGlobalRegions : rSet.has(rk);
            row.classList.toggle('is-checked', checked);
        });

        // 4. Airport Type Chips (Multi-select + Blue active)
        const tSet = new Set(st.types);
        const allTypesOn = (tSet.size === st.allTypes.length);
        document.querySelectorAll('#sx-map-filter-popover [data-sx-type]').forEach(function (btn) {
            const tk = btn.getAttribute('data-sx-type');
            const active = (tk === 'all') ? allTypesOn : (!allTypesOn && tSet.has(tk));
            btn.classList.toggle('is-active', active);
        });

        // 5. Source Chips (Multi-select + Blue active)
        const sSet = new Set(st.sources);
        const allSourcesOn = (sSet.size === st.allSources.length);
        document.querySelectorAll('#sx-map-filter-popover [data-sx-source]').forEach(function (btn) {
            const sk = btn.getAttribute('data-sx-source');
            const active = (sk === 'all') ? allSourcesOn : (!allSourcesOn && sSet.has(sk));
            btn.classList.toggle('is-active', active);
        });

        // 6. Min Rating Chips
        document.querySelectorAll('#sx-map-filter-popover [data-sx-rating]').forEach(function (btn) {
            btn.classList.toggle('is-active', Number(btn.getAttribute('data-sx-rating')) === st.minRating);
        });

        // 7. + More Badge & Reset Visibility
        let advCount = 0;
        if (!isGlobalRegions) advCount++;
        if (!allTypesOn) advCount++;
        if (!allSourcesOn) advCount++;
        if (st.gsx === 'none') advCount++;
        if (st.minRating > 0) advCount++;

        if (cMore) cMore.classList.toggle('has-active', advCount > 0);
        const moreWord = sxT('s2.filter_more_label', 'More');
        if (cMoreLbl) cMoreLbl.innerHTML = advCount > 0 ? `+ ${moreWord} (${advCount}) &#9662;` : `+ ${moreWord} &#9662;`;

        const hasAnyFilter = !isDefaultPricing || !isGlobalRegions || !allTypesOn || !allSourcesOn || st.gsx !== 'all' || st.minRating > 0;
        if (cReset) cReset.classList.toggle('hidden', !hasAnyFilter);
    };

    // -------------------------------------------------------------------------
    // 5. LOT 3: FLOATING RIGHT AIRPORT INSPECTOR & TACTICAL CONTEXT MENU
    // -------------------------------------------------------------------------
    let _inspectorMounted = false;
    let _activeInspectorTab = 'overview';
    let _contextAirport = null;

    function mountAirportInspectorPanes() {
        if (_inspectorMounted) return;
        const paneOverview = document.getElementById('sx-inspector-pane-overview');
        const paneAddons = document.getElementById('sx-inspector-pane-addons');
        const paneRunways = document.getElementById('sx-inspector-pane-runways');
        const paneGsx = document.getElementById('sx-inspector-pane-gsx');
        if (!paneOverview || !paneAddons || !paneRunways || !paneGsx) return;

        // Move existing live widgets from #radial-details-modal & #radial-sceneries-extension
        // Preserves 100% of DOM IDs, handlers, and backend bindings with zero duplication.
        const cardInfo = document.getElementById('radial-detail-lat')?.closest('.p-3');
        const cardWx = document.getElementById('radial-details-visited-btn')?.closest('.p-3');
        const cardRating = document.getElementById('radial-interactive-star-widget')?.closest('.p-3');
        const cardPrice = document.getElementById('radial-price-input')?.closest('.p-3');
        const cardRunways = document.getElementById('radial-runways-list')?.closest('.p-3');
        const cardGsx = document.getElementById('radial-gsx-container')?.closest('.p-3');
        const addonsBody = document.getElementById('radial-sceneries-extension-body');

        [cardInfo, cardWx, cardRating, cardPrice].forEach(function (card) {
            if (card) {
                card.classList.add('sx-insp-card');
                paneOverview.appendChild(card);
            }
        });

        if (addonsBody) {
            paneAddons.appendChild(addonsBody);
        }

        if (cardRunways) {
            cardRunways.classList.add('sx-insp-card');
            paneRunways.appendChild(cardRunways);
        }

        if (cardGsx) {
            cardGsx.classList.add('sx-insp-card');
            paneGsx.appendChild(cardGsx);

            const auditBtn = document.createElement('button');
            auditBtn.type = 'button';
            auditBtn.className = 'w-full h-[32px] px-3 rounded-[4px] bg-[#131C2B] hover:bg-[#1E293B] text-[#CBD5E1] hover:text-white border border-[#263244] hover:border-[#334155] text-[11px] font-sans font-bold uppercase tracking-wider transition-colors cursor-pointer';
            auditBtn.textContent = 'Open Full GSX Audit';
            auditBtn.addEventListener('click', function () {
                if (typeof window.openGsxAuditModal === 'function') {
                    window.openGsxAuditModal('ALL');
                }
            });
            paneGsx.appendChild(auditBtn);
        }

        _inspectorMounted = true;
    }

    function getCategoryMeta(ap) {
        const cat = (typeof getAirportCategory === 'function') ? getAirportCategory(ap) : 'DEFAULT';
        if (ap.has_conflict) {
            return { label: 'CONFLICT', bg: '#DC2626', dot: '#EF4444' };
        }
        if (ap.is_disabled) {
            return { label: 'DISABLED', bg: '#334155', dot: '#64748B' };
        }
        if (cat === 'PAYWARE') {
            return { label: 'PAYWARE', bg: '#9333EA', dot: '#9333EA' };
        }
        if (cat === 'ASOBO') {
            return { label: 'ASOBO', bg: '#D97706', dot: '#D97706' };
        }
        if (cat === 'DEFAULT') {
            return { label: 'DEFAULT', bg: '#475569', dot: '#475569' };
        }
        return { label: 'FREEWARE', bg: '#0891B2', dot: '#0891B2' };
    }

    function syncInspectorDynamicBadges(ap) {
        if (!ap) return;
        // 1. Addons count
        const addonsCountEl = document.getElementById('sx-insp-addons-count');
        if (addonsCountEl) {
            const sources = ap.all_sources || [];
            const nonDefault = sources.filter(function (s) {
                return !(s.pricing_type === 'Default' || (s.folder_name && s.folder_name.startsWith('msfs-default-')));
            });
            addonsCountEl.textContent = String(nonDefault.length);
        }

        // 2. Runways count
        const rwysCountEl = document.getElementById('sx-insp-runways-count');
        if (rwysCountEl) {
            const rwyCount = Array.isArray(ap.runways) ? ap.runways.length : 0;
            rwysCountEl.textContent = String(rwyCount);
        }

        // 3. GSX dot color
        const gsxDot = document.getElementById('sx-insp-gsx-dot');
        if (gsxDot) {
            const gsxBadge = document.getElementById('radial-gsx-status-badge');
            const badgeText = gsxBadge ? (gsxBadge.textContent || '').trim().toUpperCase() : '';
            if (badgeText === 'MATCH' || ap.has_gsx_profile) {
                gsxDot.style.backgroundColor = '#10B981';
            } else if (badgeText === 'CONFLICT' || badgeText === 'MISMATCH') {
                gsxDot.style.backgroundColor = '#F59E0B';
            } else {
                gsxDot.style.backgroundColor = '#475569';
            }
        }

        // 4. Visited pill sync
        const visPill = document.getElementById('sx-insp-visited-pill');
        if (visPill) {
            const visited = (typeof window.isAirportVisited === 'function') ? window.isAirportVisited(ap.icao) : false;
            const vCount = (typeof window.getAirportVisitCount === 'function') ? window.getAirportVisitCount(ap.icao) : 0;
            if (visited) {
                visPill.textContent = vCount > 1 ? `VISITED (${vCount})` : 'VISITED';
                visPill.style.backgroundColor = '#10B981';
                visPill.style.borderColor = '#10B981';
                visPill.style.color = '#090D16';
            } else {
                visPill.textContent = 'UNVISITED';
                visPill.style.backgroundColor = '#131C2B';
                visPill.style.borderColor = '#263244';
                visPill.style.color = '#94A3B8';
            }
        }

        // 5. Weather pill sync (mirrors #classic-ap-wx-badge or #radial-details-wx-badge)
        const wxPill = document.getElementById('sx-insp-wx-pill');
        if (wxPill) {
            const srcWx = document.getElementById('classic-ap-wx-badge');
            const wxTxt = (srcWx && !srcWx.classList.contains('hidden')) ? (srcWx.textContent || '').trim() : '';
            if (wxTxt) {
                wxPill.textContent = wxTxt;
                wxPill.title = srcWx.title || '';
                wxPill.classList.remove('hidden');
            } else {
                const detWx = document.getElementById('radial-details-wx-badge');
                const detTxt = detWx ? (detWx.textContent || '').trim() : '';
                if (detTxt && detTxt !== 'METAR: --') {
                    wxPill.textContent = detTxt;
                    wxPill.classList.remove('hidden');
                } else {
                    wxPill.classList.add('hidden');
                }
            }
        }
    }

    window.sxShell2RefreshAirportInspectorHeader = function (ap) {
        if (!ap) return;
        const meta = getCategoryMeta(ap);
        const dotEl = document.getElementById('sx-insp-cat-dot');
        const icaoEl = document.getElementById('sx-insp-icao-title');
        const pillEl = document.getElementById('sx-insp-cat-pill');
        const nameEl = document.getElementById('sx-insp-name');
        const locEl = document.getElementById('sx-insp-location');
        const elevEl = document.getElementById('sx-insp-elev-pill');

        const iataVal = (ap.iata && ap.iata.trim() && ap.iata.trim() !== String.fromCharCode(8212) && ap.iata.trim() !== '-')
            ? ap.iata.trim().toUpperCase()
            : '';

        if (dotEl) dotEl.style.backgroundColor = meta.dot;
        if (icaoEl) icaoEl.textContent = iataVal ? `${ap.icao} / ${iataVal}` : (ap.icao || '----');
        if (pillEl) {
            pillEl.textContent = meta.label;
            pillEl.style.backgroundColor = meta.bg;
            pillEl.style.color = '#FFFFFF';
        }
        if (nameEl) {
            const cleanName = (typeof getCleanAirportName === 'function') ? getCleanAirportName(ap.name, ap.city) : (ap.name || ap.icao);
            nameEl.textContent = cleanName || ap.icao || '';
        }
        if (locEl) {
            const cleanCity = (typeof getCleanCityName === 'function') ? getCleanCityName(ap.city) : ap.city;
            const iso = ((ap.country || ap.iso_country || '') + '').toUpperCase().trim();
            const cName = (typeof getLocalizedCountryName === 'function')
                ? getLocalizedCountryName(iso, ap.country)
                : ((typeof ISO_TO_COUNTRY_NAME !== 'undefined' && ISO_TO_COUNTRY_NAME[iso]) || ap.country || '');
            locEl.textContent = [cleanCity, cName].filter(Boolean).join(', ') || 'Location Unknown';
        }
        if (elevEl) {
            const altVal = (ap.elevation !== undefined && ap.elevation !== null)
                ? ap.elevation
                : ((ap.elevation_ft !== undefined && ap.elevation_ft !== null) ? ap.elevation_ft : null);
            elevEl.textContent = (altVal !== null) ? `ELEV ${Math.round(altVal).toLocaleString()} FT` : 'ELEV -- FT';
        }
        syncInspectorDynamicBadges(ap);
    };

    window.sxShell2SetInspectorTab = function (tabKey) {
        const valid = ['overview', 'addons', 'runways', 'gsx'];
        const target = valid.includes(tabKey) ? tabKey : 'overview';
        _activeInspectorTab = target;

        document.querySelectorAll('#sx-airport-inspector [data-sx-insp-tab]').forEach(function (btn) {
            btn.classList.toggle('is-active', btn.getAttribute('data-sx-insp-tab') === target);
        });

        valid.forEach(function (k) {
            const pane = document.getElementById(`sx-inspector-pane-${k}`);
            if (!pane) return;
            const active = (k === target);
            pane.classList.toggle('hidden', !active);
            pane.classList.toggle('flex', active);
        });

        // Re-clamp height to exact fit-content on tab switch (zero dead whitespace)
        const insp = document.getElementById('sx-airport-inspector');
        if (insp && !insp.classList.contains('hidden')) {
            insp.style.height = 'auto';
            const body = document.getElementById('sx-inspector-body');
            if (body) body.scrollTop = 0;
        }
    };

    window.sxShell2OpenAirportInspector = function (ap, initialTab) {
        if (!ap) return;
        mountAirportInspectorPanes();

        const insp = document.getElementById('sx-airport-inspector');
        if (!insp) return;

        // Close context menu if open
        const ctx = document.getElementById('sx-airport-context-menu');
        if (ctx) ctx.classList.add('hidden');

        // Keep legacy modal shells hidden so they never double-open
        const legacyDet = document.getElementById('radial-details-modal');
        const legacyScen = document.getElementById('radial-sceneries-extension');
        if (legacyDet) legacyDet.classList.add('hidden');
        if (legacyScen) legacyScen.classList.add('hidden');

        // Render all live sections via native app.js engines
        if (typeof renderRadialAirportDetails === 'function') {
            renderRadialAirportDetails(ap);
        }
        if (typeof renderRadialSceneriesExtension === 'function') {
            renderRadialSceneriesExtension(ap, false);
        }

        // Update header, counters & live status
        insp.dataset.icao = ap.icao || '';
        window.sxShell2RefreshAirportInspectorHeader(ap);

        // Position top-right cleanly below #fun-stats-banner (if visible) when not manually dragged
        const bounds = (window.windowManager && typeof window.windowManager.getViewportBounds === 'function')
            ? window.windowManager.getViewportBounds()
            : { topBound: 62, leftBound: 80, rightBound: window.innerWidth, bottomBound: window.innerHeight - 16 };
        const funBanner = document.getElementById('fun-stats-banner');
        const funVisible = !!(funBanner && !funBanner.classList.contains('hidden') && funBanner.style.display !== 'none' && funBanner.offsetHeight > 0);
        const topOffset = funVisible ? 54 : 14;

        const targetW = parseInt(insp.style.width, 10) || 420;
        const topPos = bounds.topBound + topOffset;
        const maxH = Math.max(260, bounds.bottomBound - topPos - 14);
        if (!insp._hasBeenDragged) {
            const leftPos = Math.max(bounds.leftBound + 14, bounds.rightBound - targetW - 14);
            insp.style.left = `${leftPos}px`;
            insp.style.top = `${topPos}px`;
            insp.style.right = 'auto';
            insp.style.bottom = 'auto';
            insp.style.transform = 'none';
        }
        insp.style.height = 'auto';
        if (!insp.dataset.userMaxHeight) {
            insp.style.maxHeight = `${maxH}px`;
        }

        insp.classList.remove('hidden');
        insp.classList.add('flex');

        if (window.windowManager) {
            window.windowManager.register(insp);
            if (typeof window.windowManager.bringToFront === 'function') {
                window.windowManager.bringToFront(insp);
            }
        }

        window.sxShell2SetInspectorTab(initialTab || _activeInspectorTab || 'overview');
    };

    window.sxShell2CloseAirportInspector = function (fromLegacyClose) {
        const insp = document.getElementById('sx-airport-inspector');
        if (insp) {
            insp.classList.add('hidden');
            insp.classList.remove('flex');
            insp.dataset.icao = '';
        }
        if (!fromLegacyClose && typeof window.closeClassicAirportView === 'function') {
            window.closeClassicAirportView();
        }
    };

    window.sxShell2LaunchDispatchWithAirport = function (role, explicitAp) {
        if (window.IS_LITE) {
            if (!(window.onboardingTour && window.onboardingTour.isOpen) && typeof showUnlockProModal === 'function') {
                showUnlockProModal('dispatch');
            }
            return;
        }
        const ap = explicitAp
            || (typeof currentClassicAirport !== 'undefined' && currentClassicAirport)
            || (typeof currentRadialAirport !== 'undefined' && currentRadialAirport);
        const ic = ap && ap.icao ? String(ap.icao).trim().toUpperCase() : '';
        if (!ic) return;

        // Close the Airport Inspector cleanly so Smart Dispatch & map take center stage
        window.sxShell2CloseAirportInspector(true);
        const mode = String(role || 'DEP').trim().toUpperCase();

        if (mode === 'ARR') {
            window.dispatchActiveRotation = null;
            window.dispatchFocusedLegIdx = 0;
            window.dispatchAddingNextLeg = false;
            window._previewedDispatchLegs = null;
            if (window.globalDispatchFilters && typeof window.globalDispatchFilters === 'object') {
                window.globalDispatchFilters.dep_icao = '';
                window.globalDispatchFilters.arr_icao = ic;
            }
            const depInp = document.getElementById('dispatch-dep-icao-input');
            const arrInp = document.getElementById('dispatch-arr-icao-input');
            if (depInp) depInp.value = '';
            if (arrInp) arrInp.value = ic;

            if (typeof window.openFloatingWindow === 'function') {
                window.openFloatingWindow('dispatch', null);
            }
            setTimeout(function () {
                if (window.globalDispatchFilters && typeof window.globalDispatchFilters === 'object') {
                    window.globalDispatchFilters.dep_icao = '';
                    window.globalDispatchFilters.arr_icao = ic;
                }
                const dEl = document.getElementById('dispatch-dep-icao-input');
                const aEl = document.getElementById('dispatch-arr-icao-input');
                if (dEl) dEl.value = '';
                if (aEl) aEl.value = ic;
                if (typeof window.syncDispatchFilterButtonsUI === 'function') window.syncDispatchFilterButtonsUI();
                if (typeof window.runGlobalDispatchSearch === 'function') window.runGlobalDispatchSearch(false);
                window.sxShell2SyncRailAndStatus();
            }, 60);
        } else {
            if (typeof window.openDispatchForOriginIcao === 'function') {
                window.openDispatchForOriginIcao(ic);
            } else if (typeof window.openFloatingWindow === 'function') {
                const depInp = document.getElementById('dispatch-dep-icao-input');
                if (depInp) depInp.value = ic;
                window.openFloatingWindow('dispatch', ap);
            }
        }
        window.sxShell2SyncRailAndStatus();
    };

    window.sxShell2DispatchFromInspector = function () {
        window.sxShell2LaunchDispatchWithAirport('DEP');
    };

    // Right-Click Tactical Context Menu
    window.sxShell2OpenAirportContextMenu = function (ap, leafletEvent) {
        if (!ap) return;
        _contextAirport = ap;
        const menu = document.getElementById('sx-airport-context-menu');
        if (!menu) return;

        const icaoEl = document.getElementById('sx-ctx-icao');
        const cityEl = document.getElementById('sx-ctx-city');
        const visLbl = document.getElementById('sx-ctx-visited-label');
        if (icaoEl) icaoEl.textContent = ap.icao || '----';
        if (cityEl) {
            const cleanCity = (typeof getCleanCityName === 'function') ? getCleanCityName(ap.city) : (ap.city || ap.name || '');
            cityEl.textContent = cleanCity || '';
        }
        if (visLbl) {
            const visited = (typeof window.isAirportVisited === 'function') ? window.isAirportVisited(ap.icao) : false;
            visLbl.textContent = visited
                ? ((typeof t === 'function') ? t('s2.ctx_mark_unvisited', 'Mark as Unvisited') : 'Mark as Unvisited')
                : ((typeof t === 'function') ? t('s2.ctx_mark_visited', 'Mark as Visited') : 'Mark as Visited');
        }

        const orig = leafletEvent && leafletEvent.originalEvent ? leafletEvent.originalEvent : leafletEvent;
        const rawX = (orig && typeof orig.clientX === 'number') ? orig.clientX : Math.round(window.innerWidth / 2);
        const rawY = (orig && typeof orig.clientY === 'number') ? orig.clientY : Math.round(window.innerHeight / 2);

        menu.classList.remove('hidden');
        menu.classList.add('flex');

        const rect = menu.getBoundingClientRect();
        const mw = rect.width || 216;
        const mh = rect.height || 230;
        const x = Math.min(Math.max(74, rawX + 8), window.innerWidth - mw - 12);
        const y = Math.min(Math.max(58, rawY + 8), window.innerHeight - mh - 12);

        menu.style.left = `${x}px`;
        menu.style.top = `${y}px`;
    };

    window.sxShell2CtxAction = function (action) {
        const ap = _contextAirport;
        const menu = document.getElementById('sx-airport-context-menu');
        if (menu) {
            menu.classList.add('hidden');
            menu.classList.remove('flex');
        }
        if (!ap) return;

        if (action === 'overview' || action === 'addons') {
            if (typeof showClassicAirportView === 'function') {
                showClassicAirportView(ap);
            }
            window.sxShell2OpenAirportInspector(ap, action);
            if (typeof panMapToAirport === 'function') panMapToAirport(ap);
            return;
        }
        if (action === 'dep' || action === 'arr') {
            window.sxShell2LaunchDispatchWithAirport(action === 'dep' ? 'DEP' : 'ARR', ap);
            return;
        }
        if (action === 'dispatch') {
            window.sxShell2LaunchDispatchWithAirport('DEP', ap);
            return;
        }
        if (action === 'visited') {
            if (typeof window.toggleAirportVisitedUI === 'function') {
                window.toggleAirportVisitedUI(ap.icao);
                setTimeout(function () {
                    const cur = (typeof currentRadialAirport !== 'undefined') ? currentRadialAirport : null;
                    if (cur && cur.icao === ap.icao) syncInspectorDynamicBadges(cur);
                }, 200);
            }
        }
    };

    // -------------------------------------------------------------------------
    // 6. LOT 4: UNIFIED 4-IN-1 PERFORMANCE SUITE FLOATING HUB
    // -------------------------------------------------------------------------
    let _perfHubMounted = false;
    let _activePerfTab = 'smart_lod';

    const PERF_TAB_SOURCE_MAP = {
        smart_lod: 'float-win-smart-lod',
        graphics: 'float-win-graphics',
        my_rig: 'float-win-my-rig',
        telemetry: 'float-win-telemetry'
    };

    function resolvePerfTabKey(winKey, elId) {
        const k = String(winKey || '').toLowerCase();
        const id = String(elId || '').toLowerCase();
        if (k === 'smart_lod' || id === 'float-win-smart-lod') return 'smart_lod';
        if (k === 'graphics' || id === 'float-win-graphics') return 'graphics';
        if (k === 'my_rig' || k === 'rig' || id === 'float-win-my-rig') return 'my_rig';
        if (k === 'telemetry' || k === 'blackbox' || id === 'float-win-telemetry') return 'telemetry';
        return null;
    }

    function moveModalContentChildren(srcEl, dstEl) {
        if (!srcEl || !dstEl) return;
        const children = Array.from(srcEl.children);
        children.forEach(function (child) {
            if (child.classList.contains('modal-header') || child.classList.contains('modal-resize-handle')) {
                return;
            }
            dstEl.appendChild(child);
        });
    }

    function mountUnifiedPerfHub() {
        if (_perfHubMounted) return;
        const hub = document.getElementById('sx-perf-hub-modal');
        const headerActions = document.getElementById('sx-perf-header-actions');
        if (!hub) return;

        Object.keys(PERF_TAB_SOURCE_MAP).forEach(function (tabKey) {
            const srcEl = document.getElementById(PERF_TAB_SOURCE_MAP[tabKey]);
            const paneEl = document.getElementById(`sx-perf-pane-${tabKey}`);
            if (!srcEl || !paneEl) return;

            // Preserve useful header controls per tab inside unified header actions
            if (headerActions && tabKey === 'graphics') {
                const reloadBtn = document.getElementById('opt-header-reload-usercfg-btn');
                if (reloadBtn) {
                    reloadBtn.setAttribute('data-sx-perf-action', 'graphics');
                    reloadBtn.classList.add('hidden');
                    headerActions.appendChild(reloadBtn);
                }
            } else if (headerActions && tabKey === 'my_rig') {
                const helpBtn = srcEl.querySelector('.modal-header button[onclick*="showContextHelp"]');
                if (helpBtn) {
                    helpBtn.setAttribute('data-sx-perf-action', 'my_rig');
                    helpBtn.classList.add('hidden');
                    headerActions.appendChild(helpBtn);
                }
            }

            moveModalContentChildren(srcEl, paneEl);
            srcEl.classList.add('hidden');
        });

        _perfHubMounted = true;
    }

    function triggerPerfTabLifecycle(tabKey) {
        if (tabKey === 'smart_lod') {
            if (typeof refreshSmartLodStatus === 'function') refreshSmartLodStatus();
            if (typeof fetchAndRenderSmartLodProfiles === 'function') fetchAndRenderSmartLodProfiles(true);
            if (typeof syncSmartLodTargetFpsFromSettings === 'function') syncSmartLodTargetFpsFromSettings(false);
            if (typeof updatePerformanceCockpitGauges === 'function') updatePerformanceCockpitGauges();
        } else if (tabKey === 'graphics') {
            if (typeof openGraphicsSettingsModal === 'function') {
                openGraphicsSettingsModal();
            } else {
                if (typeof loadRigDiagnostics === 'function') loadRigDiagnostics();
                if (typeof fetchAndRenderCustomProfiles === 'function') fetchAndRenderCustomProfiles(true);
            }
        } else if (tabKey === 'my_rig') {
            if (typeof loadRigDiagnostics === 'function') loadRigDiagnostics();
            if (typeof loadSystemTuningStatus === 'function') loadSystemTuningStatus(false);
        } else if (tabKey === 'telemetry') {
            if (typeof startBlackboxTelemetryPolling === 'function') startBlackboxTelemetryPolling();
            if (typeof refreshBenchmarksList === 'function') refreshBenchmarksList();
            setTimeout(function () {
                if (typeof Chart !== 'undefined' && Chart.instances) {
                    Object.values(Chart.instances).forEach(function (ch) {
                        if (ch && typeof ch.resize === 'function') ch.resize();
                    });
                }
            }, 80);
        }
    }

    function closeCompetingWorkspaces(exceptId) {
        const ids = [
            'sx-perf-hub-modal',
            'sx-library-hub-modal',
            'pilot-hub-modal',
            'float-win-hangar',
            'settings-modal'
        ];
        ids.forEach(function (id) {
            if (id === exceptId) return;
            const el = document.getElementById(id);
            if (!el || el.classList.contains('hidden')) return;
            if (id === 'pilot-hub-modal' && typeof window.closePilotHubModal === 'function') {
                window.closePilotHubModal();
            } else if (id === 'settings-modal' && typeof window.closeSettingsModal === 'function') {
                window.closeSettingsModal();
            } else if (id === 'float-win-hangar' && typeof window.closeFloatingWindow === 'function') {
                window.closeFloatingWindow('hangar');
            } else if (id === 'sx-perf-hub-modal' && typeof window.closeUnifiedPerfHub === 'function') {
                window.closeUnifiedPerfHub();
            } else if (id === 'sx-library-hub-modal' && typeof window.closeUnifiedLibraryHub === 'function') {
                window.closeUnifiedLibraryHub();
            } else {
                el.classList.add('hidden');
            }
        });
    }

    function positionCenteredFloatingHub(hubEl, preferredWidth) {
        const bounds = (window.windowManager && typeof window.windowManager.getViewportBounds === 'function')
            ? window.windowManager.getViewportBounds()
            : { topBound: 62, leftBound: 80, rightBound: window.innerWidth, bottomBound: window.innerHeight - 16 };
        const leftBound = (typeof bounds.leftBound === 'number') ? bounds.leftBound : ((typeof bounds.minLeft === 'number') ? bounds.minLeft : 80);
        const rightBound = (typeof bounds.rightBound === 'number') ? bounds.rightBound : window.innerWidth;
        const topBound = (typeof bounds.topBound === 'number') ? bounds.topBound : 62;
        const bottomBound = (typeof bounds.bottomBound === 'number') ? bounds.bottomBound : (window.innerHeight - 16);

        const availW = Math.max(420, rightBound - leftBound - 28);
        const availH = Math.max(300, bottomBound - topBound - 20);
        const targetW = Math.min(preferredWidth, availW);

        if (!hubEl._hasBeenDragged) {
            hubEl.style.width = `${targetW}px`;
            const leftPos = Math.max(leftBound + 14, leftBound + Math.round((rightBound - leftBound - targetW) / 2));
            const topPos = topBound + 12;
            hubEl.style.left = `${leftPos}px`;
            hubEl.style.top = `${topPos}px`;
            hubEl.style.right = 'auto';
            hubEl.style.bottom = 'auto';
            hubEl.style.transform = 'none';
        }
        hubEl.style.height = 'auto';
        if (!hubEl.dataset.userMaxHeight) {
            hubEl.style.maxHeight = `${availH}px`;
        }
    }

    window.switchUnifiedPerfTab = function (tabKey) {
        const valid = ['smart_lod', 'graphics', 'my_rig', 'telemetry'];
        const target = valid.includes(tabKey) ? tabKey : 'smart_lod';
        const prev = _activePerfTab;
        _activePerfTab = target;

        if (prev === 'graphics' && target !== 'graphics' && typeof stopGraphicsRuntimeGuardPolling === 'function') {
            stopGraphicsRuntimeGuardPolling();
        }

        document.querySelectorAll('#sx-perf-hub-modal [data-sx-perf-tab]').forEach(function (btn) {
            btn.classList.toggle('is-active', btn.getAttribute('data-sx-perf-tab') === target);
        });

        valid.forEach(function (k) {
            const pane = document.getElementById(`sx-perf-pane-${k}`);
            if (pane) pane.classList.toggle('hidden', k !== target);
        });

        // Show only header actions relevant to active tab
        document.querySelectorAll('#sx-perf-header-actions [data-sx-perf-action]').forEach(function (act) {
            act.classList.toggle('hidden', act.getAttribute('data-sx-perf-action') !== target);
        });

        const hub = document.getElementById('sx-perf-hub-modal');
        if (hub) {
            hub.style.height = 'auto';
            const body = document.getElementById('sx-perf-hub-body');
            if (body) body.scrollTop = 0;
            if (typeof renderIcons === 'function') renderIcons(hub);
        }

        triggerPerfTabLifecycle(target);
        window.sxShell2SyncRailAndStatus();
    };

    window.openUnifiedPerfHub = function (tabKey, event) {
        if (event && typeof event.stopPropagation === 'function') event.stopPropagation();
        if (window.IS_LITE) {
            if (!(window.onboardingTour && window.onboardingTour.isOpen) && typeof showUnlockProModal === 'function') {
                showUnlockProModal('perf');
            }
            return;
        }
        mountUnifiedPerfHub();
        const hub = document.getElementById('sx-perf-hub-modal');
        if (!hub) return;

        closeCompetingWorkspaces('sx-perf-hub-modal');
        positionCenteredFloatingHub(hub, 1040);

        hub.classList.remove('hidden');
        hub.classList.add('flex');

        if (window.windowManager) {
            window.windowManager.register(hub);
            if (typeof window.windowManager.bringToFront === 'function') {
                window.windowManager.bringToFront(hub);
            }
        }

        window.switchUnifiedPerfTab(tabKey || _activePerfTab || 'smart_lod');
    };

    window.closeUnifiedPerfHub = function () {
        const hub = document.getElementById('sx-perf-hub-modal');
        if (hub) {
            hub.classList.add('hidden');
            hub.classList.remove('flex');
        }
        if (typeof closeAllProfileDropdowns === 'function') closeAllProfileDropdowns();
        if (typeof closeAllSmartLodProfileDropdowns === 'function') closeAllSmartLodProfileDropdowns();
        if (typeof stopGraphicsRuntimeGuardPolling === 'function') stopGraphicsRuntimeGuardPolling();
        if (typeof updatePerformanceCockpitGauges === 'function') updatePerformanceCockpitGauges();
        window.sxShell2SyncRailAndStatus();
    };

    window.toggleUnifiedPerfHub = function (tabKey, event) {
        const hub = document.getElementById('sx-perf-hub-modal');
        const isOpen = hub && !hub.classList.contains('hidden');
        const target = tabKey || _activePerfTab || 'smart_lod';
        if (isOpen && (!tabKey || _activePerfTab === target)) {
            window.closeUnifiedPerfHub();
        } else {
            window.openUnifiedPerfHub(target, event);
        }
    };

    window.sxShell2RoutePerfWindow = function (action, winKey, elId, event) {
        const tab = resolvePerfTabKey(winKey, elId);
        if (!tab) return false;
        if (action === 'close') {
            window.closeUnifiedPerfHub();
        } else if (action === 'toggle') {
            window.toggleUnifiedPerfHub(tab, event);
        } else {
            window.openUnifiedPerfHub(tab, event);
        }
        return true;
    };

    // -------------------------------------------------------------------------
    // 7. LOT 5: UNIFIED 4-IN-1 LIBRARY & MAINTENANCE HUB
    // -------------------------------------------------------------------------
    let _libHubMounted = false;
    let _activeLibTab = 'audit';

    function mountUnifiedLibraryHub() {
        if (_libHubMounted) return;
        const hub = document.getElementById('sx-library-hub-modal');
        if (!hub) return;

        // 1. Conflicts pane
        const conflictModal = document.getElementById('conflict-resolution-modal');
        const conflictActiveWrap = document.getElementById('sx-lib-conflicts-active');
        if (conflictModal && conflictActiveWrap) {
            const stepNav = document.getElementById('conflict-modal-step-nav');
            if (stepNav) {
                const navRow = document.createElement('div');
                navRow.className = 'flex items-center justify-between gap-2';
                const lbl = document.createElement('span');
                lbl.className = 'text-[11px] font-sans font-bold uppercase tracking-wider text-[#94A3B8]';
                lbl.textContent = 'Resolve Duplicate Base Scenery';
                navRow.appendChild(lbl);
                navRow.appendChild(stepNav);
                conflictActiveWrap.appendChild(navRow);
            }
            moveModalContentChildren(conflictModal, conflictActiveWrap);
            conflictModal.classList.add('hidden');
        }

        // 2. Audit Addons pane
        const auditModal = document.getElementById('float-win-scenery-audit');
        const auditPane = document.getElementById('sx-lib-pane-audit');
        if (auditModal && auditPane) {
            moveModalContentChildren(auditModal, auditPane);
            auditModal.classList.add('hidden');
        }

        // 3. Dormant pane
        const dormantModal = document.getElementById('dormant-sceneries-modal');
        const dormantPane = document.getElementById('sx-lib-pane-dormant');
        if (dormantModal && dormantPane) {
            const children = Array.from(dormantModal.children);
            // Skip index 0 (the standalone modal header)
            children.slice(1).forEach(function (child) {
                dormantPane.appendChild(child);
            });
            dormantModal.classList.add('hidden');
        }

        // 4. Export & Backup pane
        const exportModal = document.getElementById('export-modal');
        const exportPane = document.getElementById('sx-lib-pane-export');
        if (exportModal && exportPane) {
            moveModalContentChildren(exportModal, exportPane);
            exportModal.classList.add('hidden');
        }

        _libHubMounted = true;
    }

    window.sxShell2RefreshLibraryConflictsPane = function (conflictIndex) {
        const emptyEl = document.getElementById('sx-lib-conflicts-empty');
        const activeEl = document.getElementById('sx-lib-conflicts-active');
        if (!emptyEl || !activeEl) return;

        const conflicts = (typeof allAirportsData !== 'undefined' && Array.isArray(allAirportsData))
            ? allAirportsData.filter(function (a) { return a && a.has_conflict; })
            : [];

        if (conflicts.length === 0) {
            emptyEl.classList.remove('hidden');
            emptyEl.classList.add('flex');
            activeEl.classList.add('hidden');
            activeEl.classList.remove('flex');
        } else {
            emptyEl.classList.add('hidden');
            emptyEl.classList.remove('flex');
            activeEl.classList.remove('hidden');
            activeEl.classList.add('flex');
            const idx = (typeof conflictIndex === 'number' && conflictIndex >= 0 && conflictIndex < conflicts.length)
                ? conflictIndex
                : 0;
            if (typeof renderConflictModalStep === 'function') {
                renderConflictModalStep(idx);
            }
        }
    };

    window.switchUnifiedLibraryTab = function (tabKey, opts) {
        const valid = ['conflicts', 'audit', 'dormant', 'export'];
        const target = valid.includes(tabKey) ? tabKey : 'audit';
        _activeLibTab = target;

        document.querySelectorAll('#sx-library-hub-modal [data-sx-lib-tab]').forEach(function (btn) {
            btn.classList.toggle('is-active', btn.getAttribute('data-sx-lib-tab') === target);
        });

        valid.forEach(function (k) {
            const pane = document.getElementById(`sx-lib-pane-${k}`);
            if (pane) pane.classList.toggle('hidden', k !== target);
        });

        const skipRender = !!(opts && opts.skipRender);
        if (target === 'conflicts') {
            window.sxShell2RefreshLibraryConflictsPane(opts && typeof opts.conflictIndex === 'number' ? opts.conflictIndex : 0);
        } else if (target === 'audit') {
            if (!skipRender && typeof renderSceneryAuditModal === 'function') {
                renderSceneryAuditModal();
            }
        } else if (target === 'dormant') {
            if (!skipRender) {
                if (typeof getDormantAirportsRows === 'function' && typeof allAirportsData !== 'undefined') {
                    if (typeof dormantSceneriesCache !== 'undefined') {
                        dormantSceneriesCache = getDormantAirportsRows(allAirportsData);
                    }
                }
                if (typeof renderDormantSceneriesRows === 'function') {
                    renderDormantSceneriesRows();
                }
            }
        } else if (target === 'export') {
            const txtEl = document.getElementById('export-scope-text');
            const scopeEl = document.querySelector('input[name="export-scope"]:checked');
            if (txtEl && scopeEl && typeof t === 'function') {
                txtEl.innerText = (scopeEl.value === 'all')
                    ? t('export.scope_all_desc', 'Exports your entire scenery collection (physical sceneries & streamed Marketplace).')
                    : t('export.scope_filtered_desc', 'Exports only the sceneries currently matching your active filters.');
            }
        }

        const hub = document.getElementById('sx-library-hub-modal');
        if (hub) {
            hub.style.height = 'auto';
            const body = document.getElementById('sx-library-hub-body');
            if (body) body.scrollTop = 0;
            if (typeof renderIcons === 'function') renderIcons(hub);
        }
        window.sxShell2SyncRailAndStatus();
    };

    window.openUnifiedLibraryHub = function (tabKey, event, opts) {
        if (event && typeof event.stopPropagation === 'function') event.stopPropagation();
        mountUnifiedLibraryHub();
        const hub = document.getElementById('sx-library-hub-modal');
        if (!hub) return;

        // Smart default tab: Conflicts if any exist, otherwise Audit Addons
        let resolvedTab = tabKey;
        if (!resolvedTab) {
            const conflicts = (typeof allAirportsData !== 'undefined' && Array.isArray(allAirportsData))
                ? allAirportsData.filter(function (a) { return a && a.has_conflict; })
                : [];
            resolvedTab = conflicts.length > 0 ? 'conflicts' : 'audit';
        }

        closeCompetingWorkspaces('sx-library-hub-modal');
        positionCenteredFloatingHub(hub, 1040);

        hub.classList.remove('hidden');
        hub.classList.add('flex');

        if (window.windowManager) {
            window.windowManager.register(hub);
            if (typeof window.windowManager.bringToFront === 'function') {
                window.windowManager.bringToFront(hub);
            }
        }

        window.switchUnifiedLibraryTab(resolvedTab, opts);
    };

    window.closeUnifiedLibraryHub = function () {
        const hub = document.getElementById('sx-library-hub-modal');
        if (hub) {
            hub.classList.add('hidden');
            hub.classList.remove('flex');
        }
        const dormantBackdrop = document.getElementById('dormant-sceneries-backdrop');
        if (dormantBackdrop) dormantBackdrop.classList.add('hidden');
        window.sxShell2SyncRailAndStatus();
    };

    window.toggleUnifiedLibraryHub = function (tabKey, event) {
        const hub = document.getElementById('sx-library-hub-modal');
        const isOpen = hub && !hub.classList.contains('hidden');
        if (isOpen && (!tabKey || _activeLibTab === tabKey)) {
            window.closeUnifiedLibraryHub();
        } else {
            window.openUnifiedLibraryHub(tabKey || null, event);
        }
    };

    // -------------------------------------------------------------------------
    // 8. LOT 5: 2-COLUMN CATEGORIZED SETTINGS WINDOW
    // -------------------------------------------------------------------------
    let _settingsCategorized = false;
    let _activeSettingsCat = 'paths';

    function classifySettingsChild(el) {
        if (!el || el.nodeType !== 1) return 'diagnostics';
        const id = el.id || '';
        if (id === 'cfg-sim-detector-section') return 'paths';
        if (id === 'cfg-simbrief-section' || id === 'cfg-pilot-callsign-section') return 'pilot';
        if (id === 'settings-nav-style-section') return 'map';
        if (id === 'settings-interactive-tour-section' || id === 'sx-settings-reset-section') return 'diagnostics';
        if (id === 'cfg-external-autofps-section' || id === 'cfg-ingame-panel-section') return 'sim';

        if (el.querySelector('#cfg-auto-scan, #settings-paths-list, #cfg-gsx-path')) return 'paths';
        if (el.querySelector('#cfg-app-language, #cfg-app-currency, #cfg-local-tz-offset')) return 'pilot';
        if (el.querySelector('#cfg-label-icao, #cfg-camera-region, #cfg-map-projection')) return 'map';
        if (el.querySelector('#cfg-close-action, #cfg-launch-with-msfs')) return 'sim';
        return 'diagnostics';
    }

    function mountCategorizedSettings() {
        if (_settingsCategorized) return;
        const body = document.getElementById('sx-settings-body');
        if (!body) return;

        Array.from(body.children).forEach(function (child) {
            const cat = classifySettingsChild(child);
            child.setAttribute('data-sx-set-group', cat);
        });

        // Hide legacy radial/classic navigation switcher row in Shell 2.0 while preserving #cfg-nav-style in DOM
        const navCtrl = document.getElementById('settings-nav-style-control');
        if (navCtrl) navCtrl.classList.add('hidden');

        _settingsCategorized = true;
        window.sxShell2SelectSettingsCategory('paths');
    }

    window.sxShell2SelectSettingsCategory = function (cat) {
        const valid = ['paths', 'pilot', 'map', 'sim', 'diagnostics'];
        const target = valid.includes(cat) ? cat : 'paths';
        _activeSettingsCat = target;

        document.querySelectorAll('#sx-settings-nav [data-sx-set-cat]').forEach(function (btn) {
            btn.classList.toggle('is-active', btn.getAttribute('data-sx-set-cat') === target);
        });

        const body = document.getElementById('sx-settings-body');
        if (body) {
            let firstVisible = true;
            Array.from(body.children).forEach(function (child) {
                const grp = child.getAttribute('data-sx-set-group');
                if (!grp) return;
                const show = (grp === target);
                child.classList.toggle('hidden', !show);
                if (show) {
                    if (firstVisible) {
                        child.classList.remove('border-t', 'pt-3', 'pt-4');
                        firstVisible = false;
                    }
                }
            });
            body.scrollTop = 0;
        }

        const modal = document.getElementById('settings-modal');
        if (modal) {
            modal.style.height = 'auto';
        }
    };

    window.sxShell2PrepareSettingsModal = function () {
        mountCategorizedSettings();
        const modal = document.getElementById('settings-modal');
        if (!modal) return;
        closeCompetingWorkspaces('settings-modal');
        positionCenteredFloatingHub(modal, 940);
        modal.style.zIndex = '5000';
        window.sxShell2SelectSettingsCategory(_activeSettingsCat || 'paths');
        if (window.windowManager) {
            window.windowManager.register(modal);
            if (typeof window.windowManager.bringToFront === 'function') {
                window.windowManager.bringToFront(modal);
            }
        }
        window.sxShell2SyncRailAndStatus();
    };

    // -------------------------------------------------------------------------
    // 9. WHAT'S NEW IN SCENERYX 2.0.0 SHOWCASE CAROUSEL MODAL
    // -------------------------------------------------------------------------
    const WHATS_NEW_TARGET_VER = '2.0.0';
    const WHATS_NEW_SLIDES = [
        {
            tier: 'free',
            category: 'NEW INTERFACE',
            title: 'Avionics Flat Matte 2.0 & Smart Map Filters',
            desc: 'A distraction-free full-bleed map shell with a slim left navigation rail, 1-click Payware / Freeware / Asobo filter pills (Shift+Click to combine), multi-select Regions checkboxes, and a top-right floating Insights & Fun Stats ticker.',
            img: 'assets/onboarding_20/wn_01_cockpit_filters.png',
            highlights: ['Payware + Freeware + Asobo Default', 'Shift+Click Multi-Select', 'Checkable Regions Dropdown']
        },
        {
            tier: 'free',
            category: 'AIRPORT WORKFLOW',
            title: '1-Click Floating Airport Inspector & Direct Dispatch',
            desc: 'Click any airport to inspect Overview, installed Addon variants, live ATIS Runways, and GSX profiles without leaving the map. Set Departure and Set Arrival launch Smart Dispatch pre-filled in one click.',
            img: 'assets/onboarding_20/wn_02_airport_inspector.png',
            highlights: ['Draggable & H+V Resizable', 'Live ATIS Runways & GSX', 'Direct Dispatch Shortcuts']
        },
        {
            tier: 'pro',
            category: 'FLIGHT OPERATIONS',
            title: 'Smart Dispatch, Multi-Leg Rotations & Route Isolation',
            desc: 'Build realistic multi-leg airline rotations synced with SimBrief OFP and GateFinder auto-gate assignment. Activate Route Scenery Isolation to keep only your route airports loaded for maximum VRAM headroom.',
            img: 'assets/onboarding_20/wn_03_smart_dispatch.png',
            highlights: ['Multi-Leg Airline Rotations', 'SimBrief OFP & GateFinder', '1-Click Route Isolation']
        },
        {
            tier: 'pro',
            category: 'PILOT CAREER',
            title: 'SimConnect Auto-Logbook & FOQA Flight Debriefs',
            desc: 'Every MSFS flight is automatically logged via SimConnect with full FOQA flight debriefs: touchdown rate (fpm & G-force), centerline precision, stabilized approach scoring, punctuality, and Career Points.',
            img: 'assets/onboarding_20/wn_04_pilot_logbook_foqa.png',
            highlights: ['SimConnect Auto-Logging', 'Detailed FOQA Grading', 'Career Points & Analytics']
        },
        {
            tier: 'pro',
            category: 'COMMUNITY & PASSPORT',
            title: 'Global Pilot Leaderboard & Scenery Passport',
            desc: 'Compare your career score and landing averages on the live Global Leaderboard, unlock career badges, and stamp every visited addon airport across your personal Scenery Passport and world route map.',
            img: 'assets/onboarding_20/wn_05_leaderboard_passport.png',
            highlights: ['Season Career Rankings', 'Regional Passport Progress', 'Unlockable Pilot Badges']
        },
        {
            tier: 'pro',
            category: 'PERFORMANCE SUITE',
            title: '4-in-1 Performance Hub & HTML Telemetry Reports',
            desc: 'Smart LOD dynamic FPS governor, MSFS Graphics presets, My Rig hardware & cache cleaner, and interactive HTML FPS / 1% Low / VRAM benchmark reports unified inside a single tabbed cockpit window.',
            img: 'assets/onboarding_20/wn_06_perf_telemetry.png',
            highlights: ['Smart LOD & Cloud Recovery', 'My Rig & Cache Maintenance', 'Per-Flight HTML Reports']
        },
        {
            tier: 'hybrid',
            category: 'HANGAR & IN-GAME EFB',
            title: 'My Hangar, 4-in-1 Library Hub & MSFS 2024 In-Game Panel',
            desc: 'Manage your aircraft fleet and liveries with SimBrief airframes, audit scenery conflicts in the 4-in-1 Library Hub, and control Dispatch, Smart LOD, Graphics, and Telemetry right inside your 2D or VR cockpit EFB.',
            img: 'assets/onboarding_20/wn_07_hangar_efb.png',
            highlights: ['Fleet & Livery Sync', '4-in-1 Library Maintenance', '2D & VR Cockpit EFB Panel']
        }
    ];

    let _whatsNewIndex = 0;
    let _whatsNewOpen = false;
    let _whatsNewIsFirstLaunch = false;

    async function isWhatsNewSeen() {
        try {
            if (localStorage.getItem('sceneryx_whats_new_seen_version') === WHATS_NEW_TARGET_VER) {
                return true;
            }
        } catch (e) {}
        if (typeof currentSettings !== 'undefined' && currentSettings && String(currentSettings.whats_new_seen_version || '') === WHATS_NEW_TARGET_VER) {
            try { localStorage.setItem('sceneryx_whats_new_seen_version', WHATS_NEW_TARGET_VER); } catch (e) {}
            return true;
        }
        if (window.pywebview && window.pywebview.api && window.pywebview.api.get_settings) {
            try {
                const rawCfg = await window.pywebview.api.get_settings();
                const cfg = (typeof rawCfg === 'string') ? JSON.parse(rawCfg) : rawCfg;
                if (cfg && String(cfg.whats_new_seen_version || '') === WHATS_NEW_TARGET_VER) {
                    try { localStorage.setItem('sceneryx_whats_new_seen_version', WHATS_NEW_TARGET_VER); } catch (e) {}
                    return true;
                }
            } catch (e) {
                console.warn('[Shell2] What\'s New backend check warning:', e);
            }
        }
        return false;
    }

    async function markWhatsNewSeen() {
        try {
            localStorage.setItem('sceneryx_whats_new_seen_version', WHATS_NEW_TARGET_VER);
            if (typeof currentSettings !== 'undefined' && currentSettings) {
                currentSettings.whats_new_seen_version = WHATS_NEW_TARGET_VER;
            }
            if (window.pywebview && window.pywebview.api && window.pywebview.api.get_settings && window.pywebview.api.save_settings) {
                const rawCfg = await window.pywebview.api.get_settings();
                const cfg = (typeof rawCfg === 'string') ? JSON.parse(rawCfg) : rawCfg;
                if (cfg && typeof cfg === 'object') {
                    cfg.whats_new_seen_version = WHATS_NEW_TARGET_VER;
                    await window.pywebview.api.save_settings(JSON.stringify(cfg));
                }
            }
        } catch (e) {
            console.warn('[Shell2] Could not persist What\'s New seen state:', e);
        }
    }

    function renderWhatsNewSlide() {
        const sxT = function (k, fb) { return (typeof t === 'function') ? t(k, fb) : fb; };
        const total = WHATS_NEW_SLIDES.length;
        const idx = Math.max(0, Math.min(total - 1, _whatsNewIndex));
        _whatsNewIndex = idx;
        const slide = WHATS_NEW_SLIDES[idx];
        const sNum = idx + 1;

        const imgEl = document.getElementById('sx-wn-img');
        const catEl = document.getElementById('sx-wn-category');
        const titleEl = document.getElementById('sx-wn-title');
        const descEl = document.getElementById('sx-wn-desc');
        const hlEl = document.getElementById('sx-wn-highlights');
        const dotsEl = document.getElementById('sx-wn-dots');
        const counterEl = document.getElementById('sx-wn-counter');
        const prevBtn = document.getElementById('sx-wn-prev');
        const nextArrow = document.getElementById('sx-wn-next-arrow');
        const nextCta = document.getElementById('sx-wn-next-btn');

        const locCat = sxT(`wn20.s${sNum}_cat`, slide.category);
        const isLite = !!window.IS_LITE;
        const locTitle = (isLite && sNum === 2)
            ? sxT('wn20.s2_title_lite', '1-Click Floating Airport Inspector & GSX Manager')
            : sxT(`wn20.s${sNum}_title`, slide.title);
        let locDesc = (isLite && sNum === 2)
            ? sxT('wn20.s2_desc_lite', 'Click any airport to inspect Overview, installed Addon variants, live ATIS Runways, ratings, pricing, and full GSX profile management without leaving the map.')
            : sxT(`wn20.s${sNum}_desc`, slide.desc);
        if (isLite && sNum === 7) {
            locDesc += ' ' + sxT('wn20.s7_note_hybrid', '4-in-1 Library Hub is included free in Lite. My Hangar & MSFS 2024 In-Game EFB Panel are part of SceneryX Pro 2.0.');
        }

        if (imgEl) {
            imgEl.src = slide.img;
            imgEl.alt = locTitle;
        }
        if (catEl) catEl.textContent = locCat;
        if (titleEl) titleEl.textContent = locTitle;
        if (descEl) descEl.textContent = locDesc;

        // Clear Free vs Pro edition indicator in What's New when running Lite
        const edPill = document.getElementById('sx-wn-edition-pill');
        if (edPill) {
            if (isLite) {
                edPill.classList.remove('hidden');
                if (slide.tier === 'free') {
                    edPill.textContent = sxT('lite.badge_free', 'FREE IN LITE');
                    edPill.style.backgroundColor = '#064E3B';
                    edPill.style.border = '1px solid #059669';
                    edPill.style.color = '#6EE7B7';
                } else if (slide.tier === 'hybrid') {
                    edPill.textContent = sxT('lite.badge_hybrid', 'LITE + PRO');
                    edPill.style.backgroundColor = '#0C4A6E';
                    edPill.style.border = '1px solid #0284C7';
                    edPill.style.color = '#7DD3FC';
                } else {
                    edPill.textContent = sxT('lite.badge_pro', 'SCENERYX PRO');
                    edPill.style.backgroundColor = '#1E293B';
                    edPill.style.border = '1px solid #D97706';
                    edPill.style.color = '#F59E0B';
                }
            } else {
                edPill.classList.add('hidden');
            }
        }
        const proCta = document.getElementById('sx-wn-pro-cta');
        if (proCta) {
            const showCta = isLite && (slide.tier === 'pro' || slide.tier === 'hybrid');
            proCta.classList.toggle('hidden', !showCta);
            if (showCta) proCta.textContent = sxT('lite.btn_get_pro', 'Get SceneryX Pro 2.0 ↗');
        }

        if (hlEl) {
            hlEl.innerHTML = '';
            (slide.highlights || []).forEach(function (label, hi) {
                const chip = document.createElement('span');
                chip.className = 'sx-wn-chip';
                const dot = document.createElement('span');
                dot.className = 'sx-wn-chip-dot';
                chip.appendChild(dot);
                const hText = (isLite && sNum === 2 && hi === 2)
                    ? sxT('wn20.s2_h3_lite', 'Full GSX Profiles Manager')
                    : sxT(`wn20.s${sNum}_h${hi + 1}`, label);
                chip.appendChild(document.createTextNode(hText));
                hlEl.appendChild(chip);
            });
        }

        if (dotsEl) {
            dotsEl.innerHTML = '';
            for (let i = 0; i < total; i++) {
                const btn = document.createElement('button');
                btn.type = 'button';
                btn.className = 'sx-wn-dot' + (i === idx ? ' is-active' : '');
                btn.setAttribute('aria-label', `Slide ${i + 1} of ${total}`);
                btn.setAttribute('aria-selected', i === idx ? 'true' : 'false');
                btn.onclick = function () {
                    window.sxWhatsNewGoTo(i);
                };
                dotsEl.appendChild(btn);
            }
        }

        if (counterEl) counterEl.textContent = `${idx + 1} / ${total}`;
        if (prevBtn) prevBtn.disabled = (idx === 0);
        if (nextArrow) nextArrow.disabled = (idx === total - 1);

        if (nextCta) {
            if (idx === total - 1) {
                nextCta.textContent = sxT('wn20.btn_get_started', 'Get Started');
                nextCta.style.backgroundColor = '#059669';
                nextCta.style.borderColor = '#059669';
            } else {
                nextCta.innerHTML = `${sxT('onboarding.btn_next', 'Next')} &rarr;`;
                nextCta.style.backgroundColor = '#0284C7';
                nextCta.style.borderColor = '#0284C7';
            }
        }
    }

    window.sxShell2OnLanguageChange = function () {
        if (typeof window.sxShell2SyncFilterChips === 'function') {
            window.sxShell2SyncFilterChips();
        }
        if (typeof window.sxShell2ApplyLiteUI === 'function') {
            window.sxShell2ApplyLiteUI();
        }
        if (_whatsNewOpen) {
            renderWhatsNewSlide();
        }
        if (window.onboardingTour && window.onboardingTour.isOpen && !window.onboardingTour._isContextualMode) {
            const st = window.onboardingTour.steps && window.onboardingTour.steps[window.onboardingTour.currentStepIndex];
            if (st && typeof window.onboardingTour._renderTooltip === 'function') {
                window.onboardingTour._renderTooltip(st, window.onboardingTour.currentStepIndex);
            }
        }
    };

    function positionWhatsNewModal(modalEl) {
        if (!modalEl) return;
        const vpW = window.innerWidth || 1280;
        const vpH = window.innerHeight || 800;
        const targetW = Math.min(860, Math.max(560, vpW - 64));
        if (!modalEl._hasBeenDragged) {
            modalEl.style.width = `${targetW}px`;
            modalEl.style.height = 'auto';
            modalEl.style.maxHeight = `${Math.max(460, vpH - 48)}px`;
            const leftPos = Math.max(16, Math.round((vpW - targetW) / 2));
            modalEl.style.left = `${leftPos}px`;
            modalEl.style.right = 'auto';
            modalEl.style.bottom = 'auto';
            modalEl.style.transform = 'none';
            // Center vertically after layout paints
            requestAnimationFrame(function () {
                const h = modalEl.getBoundingClientRect().height || 620;
                const topPos = Math.max(24, Math.round((vpH - h) / 2));
                modalEl.style.top = `${topPos}px`;
            });
        }
    }

    window.sxOpenWhatsNewModal = function (startIndex, opts) {
        const backdrop = document.getElementById('sx-whats-new-backdrop');
        const modal = document.getElementById('sx-whats-new-modal');
        if (!modal) return;
        _whatsNewIndex = (typeof startIndex === 'number') ? startIndex : 0;
        _whatsNewOpen = true;
        _whatsNewIsFirstLaunch = !!(opts && opts.isFirstLaunch);

        renderWhatsNewSlide();
        if (backdrop) backdrop.classList.remove('hidden');
        modal.classList.remove('hidden');
        modal.classList.add('flex');
        modal.style.zIndex = '9945';
        positionWhatsNewModal(modal);
        if (window.windowManager) {
            window.windowManager.register(modal);
            if (typeof window.windowManager.bringToFront === 'function') {
                window.windowManager.bringToFront(modal);
                modal.style.zIndex = '9945';
            }
        }
    };

    window.sxCloseWhatsNewModal = function (markSeen) {
        const backdrop = document.getElementById('sx-whats-new-backdrop');
        const modal = document.getElementById('sx-whats-new-modal');
        const wasFirstLaunch = _whatsNewIsFirstLaunch;
        _whatsNewOpen = false;
        _whatsNewIsFirstLaunch = false;
        if (backdrop) backdrop.classList.add('hidden');
        if (modal) {
            modal.classList.add('hidden');
            modal.classList.remove('flex');
        }
        if (markSeen !== false) {
            markWhatsNewSeen();
            if (wasFirstLaunch && window.onboardingTour && typeof window.onboardingTour.dismissPrompt === 'function') {
                window.onboardingTour.dismissPrompt(true);
            }
        }
    };

    window.sxWhatsNewGoTo = function (index) {
        if (typeof index !== 'number') return;
        _whatsNewIndex = Math.max(0, Math.min(WHATS_NEW_SLIDES.length - 1, index));
        renderWhatsNewSlide();
    };

    window.sxWhatsNewStep = function (delta) {
        const nextIdx = _whatsNewIndex + (delta || 0);
        if (nextIdx < 0 || nextIdx >= WHATS_NEW_SLIDES.length) return;
        _whatsNewIndex = nextIdx;
        renderWhatsNewSlide();
    };

    window.sxWhatsNewPrimaryAction = function () {
        if (_whatsNewIndex < WHATS_NEW_SLIDES.length - 1) {
            window.sxWhatsNewStep(1);
        } else {
            window.sxCloseWhatsNewModal(true);
        }
    };

    window.sxLaunchTourFromWhatsNew = function () {
        _whatsNewIsFirstLaunch = false;
        markWhatsNewSeen();
        window.sxCloseWhatsNewModal(false);
        if (window.onboardingTour && typeof window.onboardingTour.start === 'function') {
            setTimeout(function () {
                window.onboardingTour.start(0);
            }, 120);
        }
    };

    window.sxOpenWhatsNewFromSettings = function () {
        if (typeof window.closeSettingsModal === 'function') {
            window.closeSettingsModal();
        }
        setTimeout(function () {
            window.sxOpenWhatsNewModal(0, { isFirstLaunch: false });
        }, 120);
    };

    window.addEventListener('keydown', function (e) {
        if (_whatsNewOpen) {
            if (e.key === 'ArrowRight') {
                e.preventDefault();
                window.sxWhatsNewStep(1);
            } else if (e.key === 'ArrowLeft') {
                e.preventDefault();
                window.sxWhatsNewStep(-1);
            } else if (e.key === 'Escape') {
                e.preventDefault();
                window.sxCloseWhatsNewModal(true);
            }
            return;
        }
        if (window.onboardingTour && window.onboardingTour.isOpen && !window.onboardingTour._isContextualMode) {
            if (e.key === 'ArrowRight') {
                e.preventDefault();
                window.onboardingTour.next();
            } else if (e.key === 'ArrowLeft') {
                e.preventDefault();
                window.onboardingTour.prev();
            }
        }
    });

    // -------------------------------------------------------------------------
    // 10. SHELL 2.0 INTERACTIVE ONBOARDING TOUR (14 STEPS + POPULATED VISUALS)
    // -------------------------------------------------------------------------
    let _shell2TourInstalled = false;
    let _tourTempFunStatsShown = false;
    let _tourSavedFunStatsHtml = null;

    function cleanupShell2TourOverlays() {
        const pop = document.getElementById('sx-map-filter-popover');
        if (pop) pop.classList.add('hidden');
        const regMenu = document.getElementById('sx-region-dropdown-menu');
        if (regMenu) regMenu.classList.add('hidden');
        const ctx = document.getElementById('sx-airport-context-menu');
        if (ctx) ctx.classList.add('hidden');

        if (typeof window.sxShell2CloseAirportInspector === 'function') {
            window.sxShell2CloseAirportInspector(true);
        }
        if (typeof window.closeUnifiedPerfHub === 'function') {
            const ph = document.getElementById('sx-perf-hub-modal');
            if (ph && !ph.classList.contains('hidden')) window.closeUnifiedPerfHub();
        }
        if (typeof window.closeUnifiedLibraryHub === 'function') {
            const lh = document.getElementById('sx-library-hub-modal');
            if (lh && !lh.classList.contains('hidden')) window.closeUnifiedLibraryHub();
        }

        if (_tourTempFunStatsShown) {
            const banner = document.getElementById('fun-stats-banner');
            const content = document.getElementById('fun-stats-content');
            if (banner) banner.classList.add('hidden');
            if (content && _tourSavedFunStatsHtml !== null) {
                content.innerHTML = _tourSavedFunStatsHtml;
            }
            _tourTempFunStatsShown = false;
            _tourSavedFunStatsHtml = null;
        }
    }

    function buildShell2TourSteps(tour) {
        return [
            {
                id: 's2_welcome',
                isNew: true,
                tier: 'hybrid',
                liteNoteKey: 'lite.tour_welcome_note',
                defaultLiteNote: 'Lite includes Map, 3D Globe, Filters, Airport Inspector, GSX Manager & Library Hub free forever. Dispatch, Pilot Hub, Hangar, Perf Suite & VR Panel are in SceneryX Pro.',
                targetSelector: '#sx-left-rail',
                preferredPlacement: 'right',
                titleKey: 'onboarding20.step_welcome_title',
                defaultTitle: 'Welcome to SceneryX 2.0 Cockpit Shell',
                bodyKey: 'onboarding20.step_welcome_body',
                defaultBody: 'Your workspace is now a full-bleed interactive map paired with this slim navigation rail. Jump between Map, Smart Dispatch, Pilot Hub, My Hangar, Performance Suite, Library Hub, and Settings in one click.',
                mediaImage: 'assets/onboarding_20/wn_01_cockpit_filters.png',
                beforeEnter: async () => {
                    tour._cleanupOpenedModals();
                    window.sxShell2SyncRailAndStatus();
                }
            },
            {
                id: 's2_search',
                tier: 'free',
                targetSelector: '#search-input',
                preferredPlacement: 'bottom',
                titleKey: 'onboarding20.step_search_title',
                defaultTitle: 'Universal Airport Search (Ctrl+K)',
                bodyKey: 'onboarding20.step_search_body',
                defaultBody: 'Press Ctrl+K from anywhere or type an ICAO code, airport name, city, or country to jump straight to any airport on the globe and open its Airport Inspector.',
                beforeEnter: async () => {
                    tour._cleanupOpenedModals();
                }
            },
            {
                id: 's2_filters_bar',
                isNew: true,
                tier: 'free',
                targetSelector: '#sx-map-filter-bar',
                preferredPlacement: 'bottom',
                titleKey: 'onboarding20.step_filters_title',
                defaultTitle: '1-Click Map Filters & Shift+Click Combining',
                bodyKey: 'onboarding20.step_filters_body',
                defaultBody: 'Payware, Freeware, and Asobo sceneries are highlighted in active blue by default. Click any pill to isolate a category, or hold Shift+Click to combine multiple categories effortlessly.',
                beforeEnter: async () => {
                    tour._cleanupOpenedModals();
                    window.sxShell2SyncFilterChips();
                }
            },
            {
                id: 's2_filters_regions',
                isNew: true,
                tier: 'free',
                targetSelector: '#sx-map-filter-popover',
                preferredPlacement: 'right',
                titleKey: 'onboarding20.step_regions_title',
                defaultTitle: 'Multi-Select Regions & Advanced Filters',
                bodyKey: 'onboarding20.step_regions_body',
                defaultBody: 'Click + More to check and combine multiple world Regions, filter by airport category (International, Regional, GA, Heli), filter by Community/Official source or rating, or hit Reset All in one click.',
                beforeEnter: async () => {
                    tour._cleanupOpenedModals();
                    const pop = document.getElementById('sx-map-filter-popover');
                    if (pop) pop.classList.remove('hidden');
                    const regMenu = document.getElementById('sx-region-dropdown-menu');
                    if (regMenu) regMenu.classList.remove('hidden');
                    window.sxShell2SyncFilterChips();
                    await new Promise(r => setTimeout(r, 50));
                },
                beforeExit: async () => {
                    const pop = document.getElementById('sx-map-filter-popover');
                    if (pop) pop.classList.add('hidden');
                    const regMenu = document.getElementById('sx-region-dropdown-menu');
                    if (regMenu) regMenu.classList.add('hidden');
                }
            },
            {
                id: 's2_fun_stats',
                isNew: true,
                tier: 'free',
                targetSelector: '#fun-stats-banner',
                preferredPlacement: 'bottom',
                titleKey: 'onboarding20.step_fun_stats_title',
                defaultTitle: 'Floating Insights & Fun Stats Ticker',
                bodyKey: 'onboarding20.step_fun_stats_body',
                defaultBody: 'Discover aviation records across your installed sceneries (longest runway, highest elevation, furthest polar outpost) and click any stat to fly straight there. Toggle it anytime in Settings > Map & Display.',
                beforeEnter: async () => {
                    tour._cleanupOpenedModals();
                    const banner = document.getElementById('fun-stats-banner');
                    const content = document.getElementById('fun-stats-content');
                    if (banner && banner.classList.contains('hidden')) {
                        _tourTempFunStatsShown = true;
                        _tourSavedFunStatsHtml = content ? content.innerHTML : null;
                        banner.classList.remove('hidden');
                    }
                    if (content && !content.textContent.trim()) {
                        if (_tourSavedFunStatsHtml === null) _tourSavedFunStatsHtml = content.innerHTML;
                        content.innerHTML = 'LONGEST RUNWAY: <span class="font-mono font-bold text-[#F59E0B] ml-1">KDEN (16,000 FT)</span>';
                    }
                    await new Promise(r => setTimeout(r, 40));
                }
            },
            {
                id: 's2_map_switcher',
                tier: 'hybrid',
                liteNoteKey: 'lite.tour_map_hybrid_note',
                defaultLiteNote: 'Free in Lite: 2D Map & 3D Globe. Pro: VFR/IFR Charts & live Day/Night solar overlay.',
                targetSelector: '#map-projection-switcher',
                preferredPlacement: 'top',
                titleKey: 'onboarding20.step_map_switcher_title',
                defaultTitle: '2D Planisphere, 3D Globe, Themes & Solar Terminator',
                bodyKey: 'onboarding20.step_map_switcher_body',
                defaultBody: 'Switch between crisp 2D Map and interactive 3D Terrestrial Globe, choose your favorite chart theme (Avionics Blue, Satellite, Dark Aviation, VFR), and preview live Day/Night solar illumination.',
                beforeEnter: async () => {
                    tour._cleanupOpenedModals();
                }
            },
            {
                id: 's2_airport_inspector',
                isNew: true,
                tier: 'free',
                targetSelector: '#sx-airport-inspector',
                preferredPlacement: 'left',
                titleKey: 'onboarding20.step_inspector_title',
                defaultTitle: '1-Click Floating Airport Inspector & Direct Dispatch',
                liteTitleKey: 'wn20.s2_title_lite',
                defaultLiteTitle: '1-Click Floating Airport Inspector & GSX Manager',
                bodyKey: 'onboarding20.step_inspector_body',
                defaultBody: 'Left-click any airport to inspect Overview, installed Addons, active ATIS Runways, and GSX profiles without blocking the map. Click Set Departure or Set Arrival to launch Smart Dispatch pre-filled immediately.',
                liteBodyKey: 'wn20.s2_desc_lite',
                defaultLiteBody: 'Click any airport to inspect Overview, installed Addon variants, live ATIS Runways, ratings, pricing, and full GSX profile management without leaving the map.',
                mediaImage: 'assets/onboarding_20/wn_02_airport_inspector.png',
                beforeEnter: async () => {
                    tour._cleanupOpenedModals();
                    const lfpg = (typeof tour._getLfpgTourAirport === 'function')
                        ? tour._getLfpgTourAirport()
                        : { icao: 'LFPG', iata: 'CDG', name: 'Paris Charles de Gaulle', city: 'Paris', country: 'France', lat: 49.0097, lon: 2.5479, type: 'International', pricing: 'Payware', elevation: 392 };
                    if (typeof window.showClassicAirportView === 'function') {
                        window.showClassicAirportView(lfpg);
                    } else if (typeof window.sxShell2OpenAirportInspector === 'function') {
                        window.sxShell2OpenAirportInspector(lfpg, 'overview');
                    }
                    if (typeof window.sxShell2SetInspectorTab === 'function') {
                        window.sxShell2SetInspectorTab('overview');
                    }
                    await new Promise(r => setTimeout(r, 80));
                }
            },
            {
                id: 's2_smart_dispatch',
                isNew: true,
                tier: 'pro',
                targetSelector: '#sx-rail-dispatch',
                preferredPlacement: 'right',
                titleKey: 'onboarding20.step_dispatch_title',
                defaultTitle: 'Smart Dispatch, Multi-Leg Rotations & Route Isolation',
                bodyKey: 'onboarding20.step_dispatch_body',
                defaultBody: 'Plan single flights or chain multi-leg airline rotations synced with SimBrief OFP and GateFinder auto-gates. Activate Route Isolation so MSFS loads only your active route airports for smoother performance.',
                mediaImage: 'assets/onboarding_20/wn_03_smart_dispatch.png',
                beforeEnter: async () => {
                    tour._cleanupOpenedModals();
                }
            },
            {
                id: 's2_pilot_logbook',
                isNew: true,
                tier: 'pro',
                targetSelector: '#btn-pilot-hub',
                preferredPlacement: 'right',
                titleKey: 'onboarding20.step_logbook_title',
                defaultTitle: 'Pilot Hub: SimConnect Auto-Logbook & FOQA Debriefs',
                bodyKey: 'onboarding20.step_logbook_body',
                defaultBody: 'Your flights are tracked automatically from takeoff to shutdown via SimConnect. Review every landing with FOQA debriefs covering touchdown rate (fpm & G-force), centerline precision, stabilized approach, and Career Points.',
                mediaImage: 'assets/onboarding_20/wn_04_pilot_logbook_foqa.png',
                beforeEnter: async () => {
                    tour._cleanupOpenedModals();
                }
            },
            {
                id: 's2_leaderboard_passport',
                isNew: true,
                tier: 'pro',
                targetSelector: '#btn-pilot-hub',
                preferredPlacement: 'right',
                titleKey: 'onboarding20.step_leaderboard_title',
                defaultTitle: 'Global Pilot Leaderboard & Scenery Passport',
                bodyKey: 'onboarding20.step_leaderboard_body',
                defaultBody: 'Climb seasonal career rankings against fellow pilots, unlock achievement badges, and stamp every visited addon airport on your Scenery Passport to track regional exploration across your collection.',
                mediaImage: 'assets/onboarding_20/wn_05_leaderboard_passport.png',
                beforeEnter: async () => {
                    tour._cleanupOpenedModals();
                }
            },
            {
                id: 's2_my_hangar',
                isNew: true,
                tier: 'pro',
                targetSelector: '#sx-rail-hangar',
                preferredPlacement: 'right',
                titleKey: 'onboarding20.step_hangar_title',
                defaultTitle: 'My Hangar: Fleet, Liveries & SimBrief Airframes',
                bodyKey: 'onboarding20.step_hangar_body',
                defaultBody: 'Browse all installed MSFS aircraft and liveries automatically scanned from your Community and Official folders, match custom SimBrief airframes, and assign your active aircraft directly into Smart Dispatch.',
                mediaImage: 'assets/onboarding_20/wn_07_hangar_efb.png',
                beforeEnter: async () => {
                    tour._cleanupOpenedModals();
                }
            },
            {
                id: 's2_perf_suite',
                isNew: true,
                tier: 'pro',
                targetSelector: '#sx-rail-perf',
                preferredPlacement: 'right',
                titleKey: 'onboarding20.step_perf_title',
                defaultTitle: '4-in-1 Performance Suite & HTML Telemetry Reports',
                bodyKey: 'onboarding20.step_perf_body',
                defaultBody: 'Open the unified Performance Suite for Smart LOD dynamic scaling, MSFS Graphics presets, My Rig & Cache maintenance, and per-flight HTML benchmark reports tracking FPS, 1% Lows, VRAM, and TLOD.',
                mediaImage: 'assets/onboarding_20/wn_06_perf_telemetry.png',
                beforeEnter: async () => {
                    tour._cleanupOpenedModals();
                }
            },
            {
                id: 's2_library_hub',
                isNew: true,
                tier: 'free',
                targetSelector: '#sx-library-hub-modal',
                preferredPlacement: 'bottom',
                titleKey: 'onboarding20.step_library_title',
                defaultTitle: '4-in-1 Library & Maintenance Hub',
                bodyKey: 'onboarding20.step_library_body',
                defaultBody: 'Resolve duplicate airport conflicts, audit addon packages, restore Dormant sceneries stored on disk, or export your entire scenery inventory to CSV / JSON backups from one unified tabbed window.',
                beforeEnter: async () => {
                    tour._cleanupOpenedModals();
                    if (typeof window.openUnifiedLibraryHub === 'function') {
                        window.openUnifiedLibraryHub('conflicts');
                    }
                    const lh = document.getElementById('sx-library-hub-modal');
                    if (lh) {
                        lh.style.top = '66px';
                    }
                    await new Promise(r => setTimeout(r, 80));
                }
            },
            {
                id: 's2_settings_efb',
                isNew: true,
                tier: 'hybrid',
                liteNoteKey: 'lite.tour_settings_hybrid_note',
                defaultLiteNote: 'Free in Lite: MSFS Paths, Map & Display, Diagnostics. Pro: SimBrief integration & 2D/VR In-Game EFB Panel.',
                targetSelector: '#btn-footer-settings',
                preferredPlacement: 'right',
                titleKey: 'onboarding20.step_settings_title',
                defaultTitle: '2-Column Settings & MSFS 2024 In-Game EFB Panel',
                bodyKey: 'onboarding20.step_settings_body',
                defaultBody: 'Configure MSFS paths, SimBrief credentials, map display preferences, and install the synced 2D/VR MSFS In-Game EFB Panel in one click. You can replay What\'s New or this tour anytime under Diagnostics & Data.',
                mediaImage: 'assets/onboarding_20/wn_07_hangar_efb.png',
                beforeEnter: async () => {
                    tour._cleanupOpenedModals();
                }
            }
        ];
    }

    function installShell2OnboardingTour() {
        if (_shell2TourInstalled) return;
        const tour = window.onboardingTour;
        if (!tour) return;

        const shell2Steps = buildShell2TourSteps(tour);
        tour.steps = shell2Steps.slice();
        tour._allSteps = shell2Steps.slice();

        // Extend cleanup to close all Shell 2.0 floating panels and popovers cleanly
        if (typeof tour._cleanupFloatingWindows === 'function' && !tour._sx2CleanupWrapped) {
            const origCleanup = tour._cleanupFloatingWindows.bind(tour);
            tour._cleanupFloatingWindows = function () {
                cleanupShell2TourOverlays();
                origCleanup();
            };
            tour._sx2CleanupWrapped = true;
        }

        // First launch of 2.0.0 shows "What's New in 2.0.0" carousel modal instead of bare text welcome prompt
        if (!tour._sx2AutoPromptWrapped) {
            tour.checkAutoPrompt = async function () {
                try {
                    if (_whatsNewOpen || tour.isOpen) return;
                    const discModal = document.getElementById('disclaimer-modal');
                    if (discModal && !discModal.classList.contains('hidden')) return;
                    const rescanModal = document.getElementById('rescan-modal');
                    if (rescanModal && !rescanModal.classList.contains('hidden')) return;
                    const splash = document.getElementById('splash-screen');
                    if (splash && !splash.classList.contains('hidden') && splash.style.display !== 'none') return;

                    const seenWhatsNew = await isWhatsNewSeen();
                    if (!seenWhatsNew) {
                        window.sxOpenWhatsNewModal(0, { isFirstLaunch: true });
                    }
                } catch (err) {
                    console.warn('[Shell2] First-launch What\'s New check warning:', err);
                }
            };
            tour._sx2AutoPromptWrapped = true;
        }

        _shell2TourInstalled = true;
    }

    // Install immediately so startup callbacks use Shell 2.0 tour & What's New flow
    installShell2OnboardingTour();

    // -------------------------------------------------------------------------
    // 11. BOOTSTRAP & LIGHTWEIGHT PERIODIC SYNC
    // -------------------------------------------------------------------------
    function bootstrapShell2() {
        // Force Classic-compatible data state (no radial wheel popups on click in Shell 2.0)
        if (document.body) {
            document.body.classList.add('sx-shell-2');
        }
        installShell2OnboardingTour();
        mountAirportInspectorPanes();
        mountUnifiedPerfHub();
        mountUnifiedLibraryHub();
        mountCategorizedSettings();
        window.sxShell2ApplyLiteUI();
        window.sxShell2SyncRailAndStatus();
        window.sxShell2SyncFilterChips();

        // Invalidate Leaflet map size after layout settles so 52px header + 68px rail fill cleanly
        setTimeout(function () {
            if (typeof map !== 'undefined' && map && typeof map.invalidateSize === 'function') {
                map.invalidateSize(false);
            }
            window.sxShell2ApplyLiteUI();
            window.sxShell2SyncRailAndStatus();
            window.sxShell2SyncFilterChips();
        }, 350);

        // Lightweight UI state observer (750ms) to keep rail highlights, dots, badges & inspector live
        setInterval(function () {
            window.sxShell2SyncRailAndStatus();
            window.sxShell2SyncFilterChips();
            const insp = document.getElementById('sx-airport-inspector');
            if (insp && !insp.classList.contains('hidden')) {
                const cur = (typeof currentRadialAirport !== 'undefined' && currentRadialAirport)
                    || (typeof currentClassicAirport !== 'undefined' && currentClassicAirport);
                if (cur) syncInspectorDynamicBadges(cur);
            }
        }, 750);
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', bootstrapShell2);
    } else {
        bootstrapShell2();
    }
})();
