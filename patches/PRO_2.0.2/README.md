# SceneryX - Patch PRO_2.0.2

**Release Date:** December 9, 2026
**Channel:** `Updates/patches`

## What's New in SceneryX 2.0.2

### 1. MSFS 2020 / MSFS 2024 Separation & Scenery Detection Fixes
- **Strict MSFS 2020 / MSFS 2024 Profile Isolation:** Automatic simulator detection with clear version identification and isolated scanning, hangar, rig optimization, and telemetry paths when both MSFS 2020 and MSFS 2024 are installed.
- **Orbx Central & Symlinked Library Detection Fix:** Cycle-safe symlink/junction traversal, nested `.fsarchive` scanning, and upgraded vendor normalization (`Orbx`, `Northern Sky`, `FSDG`, `Digital Design`, etc.) so payware add-ons installed via Orbx Central or MSFS Addons Linker are never misclassified as Default MSFS.
- **Settings Folder Persistence & GateFinder `Browse...` Fix:** Fixed atomic partial settings saves so custom Community / Official / GSX paths are never overwritten on reload, and fixed the invalid pywebview file filter that prevented clicking the GateFinder `Browse...` button.

### 2. Dispatch, Pause/Resume & Rotation Completion Fixes
- **1-Click Airborne Pause / Resume & Critical `on_ground` Fix:** Fixed a critical telemetry crash when pausing mid-flight on Leg 2+, simplified airborne pause to a direct 1-click `PAUSE` / `RESUME` toggle, added a clear `PAUSED` badge on the active leg tab, and hid the ambiguous `CANCEL` button while paused.
- **Pause & Sim-Rate Schedule Compensation Protection:** Fixed periodic SimBrief OFP resyncs that previously reset compensated arrival times (`STA`) after an airborne pause or `x2`/`x4` time compression, and added automatic post-resume Live-Time snap compensation plus inter-leg clock rebalancing (up to `x4` max Sim Rate).
- **Automatic Return to Map on Final Leg Completion:** Completing the final leg of a rotation (`N/N COMPLETE`) now immediately unlocks the map, clears route arcs and `ALT` badges, hides the floating pill, and resets Dispatch cleanly for your next flight.
- **Floating Rotation Pill Polish:** Widened the floating pill to display full callsigns without truncation and removed the bottom green bar.

### 3. In-Game Panel V2.0.2 & FOQA Approach Calibration
- **Redesigned 2-Column In-Game Panel Header:** Split the upper cockpit header into a larger left-aligned Flight Identity block (enlarged airline logo, callsign, aircraft, registration) and a right-aligned Live Status block with a high-contrast `24 px` countdown (`GATE IN 31M`, distance chip) and 1-click airborne `PAUSE` / `RESUME`.
- **Calibrated Glidepath Stability & Runway-Aware Challenges:** Aiming-point glidepath calibration with `300 ft RA` cutoff and soft penalty separation (`-6 pts`) prevents false `UNSTABILIZED` penalties on smooth approaches, and technical approach challenges (e.g. `LFRB` `07R` vs standard ILS `25L`) are now strictly scoped to the assigned or actual landed runway.
