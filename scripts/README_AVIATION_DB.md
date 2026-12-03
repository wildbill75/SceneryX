# SceneryX 2.0 — 2026 Aviation Database Refresh Pipeline

This folder contains the local, reproducible maintenance pipeline for keeping SceneryX's offline aviation datasets (`airports.json`, `airport_runways.json`, `airlines_2026.json`, `web/airlines_iata.json`, `airport_routes.json`, `airport_airlines.json`, and cached `installed_airports.json`) synchronized with real-world 2026 operations.

## Files
- `update_aviation_db.py`: End-to-end ingestion, sanitization, cache reconciliation, and verification CLI (`--all`, `--phase2`, `--phase3`, `--verify`, `--force-download`).
- `2026_hub_overrides.json`: Curated carrier hub restructuring rules supporting `"exact_replace"`, `"ensure_included"`, and `"exclude"` modes (e.g., Paris-Orly `LFPO` Air France strictly `LFKJ/LFKB/LFKC/LFKF`, `Transavia France` expansion, `Corsair International` TGV-Air exclusion, UK `TUI Airways` leisure bases, Indian `Akasa Air` hubs).
- `2026_aviation_overrides.json`: Master 2026 airlines registry overrides (`active: true` vs `active: false` historic Hangar livery carriers, reassigned IATA codes, and closed legacy commercial hubs).

## One-Command Full Refresh
From `D:\SceneryX`:
```powershell
python scripts/update_aviation_db.py --all --force-download
```
- Downloads fresh `OurAirports` (`airports.csv`, `runways.csv`) and weekly `Jonty/airline-route-data` (`airline_routes.json`).
- Preserves 100% of MSFS 2020/2024 airport ICAOs while flagging `commercial_closed` legacy hubs (`EDDT`, `LTBA`, `ZBNY`, `SPIM`, etc.).
- Purges all defunct carriers (`active: false`) from `DISPATCH` while preserving historic livery recognition in `MY HANGAR`.
- Syncs `installed_airports.json` caches and runs the automated sanity check suite (`--verify`).
