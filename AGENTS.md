# ForeverTicker — Agent Context & Engineering Guide

## Overview
ForeverTicker (`foreverticker.com`) is a free, ad-free, tracker-free quantitative market terminal, crafting/leveling solver, WoW Lua addon, and Windows system-tray companion for *World of Warcraft: Forever*.
- **Hosting:** self-hosted Linux server; FastAPI app served by uvicorn on `127.0.0.1:8484` behind a Cloudflare Tunnel. See `docs/DEPLOY.md`. Host names, usernames and IPs belong in the private `.env`, never in this repo.
- **Database:** `foreverticker.db` next to `api.py` (SQLite, WAL mode).

## Tech Stack & Key Files
- **API:** `api.py` (routes, caching, analytics, addon feed), `pricing.py` (the ONE price lookup + recipe cost function used by the website and `Data.lua`), `crowd.py` (opt-in crowd uploads, median rollups, outlier clamp), `leveling.py` (leveling solver), `netutil.py` (client IP; trusts `cf-connecting-ip` only from loopback).
- **Data jobs:** `collector.py` (Blizzard AH snapshots → `hourly_ticks`, `latest_ticks`, `daily_ohlc`; prunes raw ticks after `TICK_RETENTION_DAYS`), `sync_tsm_direct.py`, `sync_forever_recipes.py`, `fetch_release.py` (mirrors the signed GitHub exe for old companions).
- **Frontend:** `static/index.html`. Escape every API string with `esc()` before writing it to `innerHTML`.
- **WoW Addon (Lua):** `addon/Core.lua`. Blizzard UI policy compliant — no memory reading or automation.
- **Windows Companion (C# / .NET Framework 4.8):** `addon/ForeverTickerApp.cs`. Built only by `.github/workflows/release.yml`; self-updates only from GitHub Releases after verifying the signed `SHA256SUMS.txt` (see `docs/RELEASING.md`).

## Rules
1. Run `python -m pytest -q tests` before pushing. CI runs it plus a companion compile check on every PR.
2. Craft costs: change `pricing.py`, never re-implement cost math in a route or in the `Data.lua` builder. `Core.lua` reads keyed item rows (`row.p5`, `row.rm_mv`) and positional `crafts` / `crowd` rows; keep those layouts in sync.
3. Never build or serve a locally compiled `ForeverTicker.exe`. Never fetch addon code from the data server.
4. Keep `addon/ForeverTickerApp.cs` helpers (`AllowedHosts`, `EnsureAllowedHttpsUrl`, `EnsureSafeAddonFile`) inside `MainForm`, and `ReleaseVerifier` at namespace level.
5. Respect Blizzard UI Add-On Policy and keep licensing/privacy guarantees intact (zero PII, zero login, noncommercial).

## Open Tasks
- Split `static/index.html` into `app.js` + `styles.css` so the CSP can drop `'unsafe-inline'`.
- `Data.lua` is still executable Lua served by foreverticker.com; consider signing it or moving the addon to a pure-data format.
