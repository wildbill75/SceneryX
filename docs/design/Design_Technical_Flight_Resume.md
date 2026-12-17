# Design: resume a flight after SceneryX or MSFS was closed

## Problem

The OUT/OFF times of the leg in progress only lived in memory, and were wiped on purpose when SceneryX
closed or SimConnect dropped (so a half-tracked leg can never be logged as a real flight). A rotation with no
finished leg was not kept at restart either. Closing SceneryX mid-flight therefore lost the leg.

## Two cases

1. **SceneryX closed or restarted, MSFS kept flying** (same MSFS process). Picked up automatically.
2. **MSFS quit or crashed, flight reloaded later** (another MSFS process). Proposed to the pilot (step 2, see below).

## What is persisted

`%APPDATA%\SceneryX\active_flight_checkpoint.json` (+ `.prev`, the previous generation), written by
`flight_resume.py`:

* every ~10 s while a leg is between OUT and IN, and at once on OUT / OFF / ON and when SceneryX closes;
* the full rotation state (same keys as `active_rotation.json`, including the leg's OOOI entry), the last
  SimConnect reading (position, aircraft title and tail number, fuel, sim clocks), a FOQA snapshot and the
  MSFS process identity (pid + start time);
* atomic (`tmp` + `os.replace`), checksummed, `fsync` on events. A truncated or edited file is ignored and the
  previous generation is used.

`logbook.db` is never written by this feature. A leg only reaches it through the normal IN path.

## Detection (SimConnect)

Once SimConnect shows an aircraft at a stable position, `flight_resume.evaluate_candidate` compares it with the
checkpoint:

| check | rule |
|---|---|
| aircraft | same tail number (or title when there is none) |
| process | same MSFS pid + start time, else (identity unreadable) the sim clock moved with the wall clock |
| position | same process: within what 700 kt at x4 could cover in the elapsed time (5 NM if on the ground both times); restarted MSFS: within 40 NM airborne, 1.5 NM on the ground |
| age | at most 7 days |

Verdicts: `auto` (same process), `prompt` (restarted MSFS), `reject`.

## What happens on a pick-up

* The rotation comes back from the checkpoint, completed legs are re-read from `logbook.db` (a leg already in
  the logbook is never resumed).
* The leg's "previous tick" readings are cleared so the gap is not counted as flight time or mistaken for a
  teleport, and `off_sim_session_id` is set to the new SimConnect session (otherwise the existing session-restart
  guard would wipe the leg).
* If the aircraft was airborne, the gap (sim time) is credited as airborne time. A SceneryX pause only stays if
  MSFS is still paused.
* The FOQA monitor is reset; the pre-gap snapshot is kept in the OOOI entry as `foqa_pre_gap`.
* The leg is flagged `resumed` with `resume_gap_sec`.

### Landing during the gap

If the aircraft was airborne at the checkpoint and is on the ground now, the touchdown was never measured.
The leg gets `landing_unobserved`: the touchdown-rate requirement of the logbook validator is waived for that
flag only (all other checks stay), no landing grade or landing points can exist, and the leg is stored with
`resumed = 1`, `landing_unobserved = 1`, `leaderboard_excluded = 1`. `compute_local_pilot_profile` leaves such
legs (and their rotation, for "best rotation") out of what is sent to the online ranking. They still count in
the local logbook. Known limit: a rotation completion bonus is still part of the career points.

## UI

`get_flight_resume_state()` (also under `flight_resume` in the rotation snapshot) returns the notice. The
desktop app re-hydrates the rotation and shows a banner (EN/FR): "Flight resumed: LFPG → EGLL. Tracking was
interrupted for N min." with **Abandon** (two clicks; resets the leg like a crash did and deletes the checkpoint,
nothing is logged) and **OK**.

## Not in step 1

* Case 2 (restarted MSFS) is detected and kept as `pending`, but not applied and not shown: it needs the
  Resume / Abandon / Later prompt (desktop + in-game panel) and the time shift of the leg's recorded times when
  the restored sim clock differs from the checkpoint's.
