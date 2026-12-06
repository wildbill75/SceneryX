# SceneryX - Patch PRO_2.0.1

**Release Date:** December 6, 2026
**Channel:** `Updates/patches`

## What's New in SceneryX 2.0.1

### 1. Dispatch, Rotation Operations & Crash Protection
- **Cancel Rotation While MSFS Is Running:** Cancel or switch an active rotation from both the main Dispatch panel and the floating mini-pill even while Flight Simulator is open; active scenery isolation arms automatic restoration when MSFS closes.
- **Automatic Sim Clock Sync & Stale Schedule Self-Heal:** Pre-departure Dispatch clocks automatically sync to live MSFS Zulu time (unless manually pinned to Real UTC) and purge stale overnight `00:XX Z` schedules.
- **Scheduled (`STD`/`STA`) vs. Actual Block Times (`OUT`/`OFF`/`EST`):** Preserves original SimBrief scheduled departure and arrival times while clearly showing live actual pushback (`OUT`), takeoff (`OFF`), and estimated arrival (`EST`) deltas underneath.
- **Crash & SimConnect Disconnect Protection (17B):** Mid-flight simulator crashes or disconnects can no longer falsely finalize an unfinished leg, log a bogus `DIVERTED` flight, or award points without real landing telemetry. Rotations stay cleanly resumable via `RESUME ROTATION`, and completed rotations hide dead resume controls.

### 2. Airframe-Calibrated FOQA, Telemetry & UI Fixes
- **Airframe-Calibrated Tail Strike & Wingtip Detection:** Replaced the fixed `9.5°` / `<15 ft RA` rule with FCTM airframe-specific clearance limits (A318/A319, A320, A321, B737, widebodies, regionals, turboprops), wheel-AGL calibration, 20 Hz takeoff capture, debounce filtering, and phase-accurate debriefs.
- **Retroactive Logbook Cleanup & Structural Penalties:** Automatically cleans legacy false-positive Tail Strike / Wingtip alerts in `logbook.db` on startup (with `.bak_201_ts` backup) while applying real `-30 pts` Airmanship + `C (x0.75)` cap on confirmed future strikes.
- **Zero-Telemetry Guards & Blackbox Fix:** Missing touchdown telemetry can no longer default Airmanship to `100%` or pass landing challenges. Fixed Blackbox immediate-stop recording race conditions in both Desktop Shell 2.0 and `sceneryx-ingame-panel` v2.0.1, plus filtered phantom `KBFI` pre-spawn GPS coords.
- **Flicker-Free French UI & Version Badge:** Eliminated the 3-5 second visual jump in French mode and updated the topbar edition badge to display the exact version (`PRO 2.0.1`).
