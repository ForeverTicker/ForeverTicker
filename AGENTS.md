# ForeverTicker — Agent Context & Engineering Guide

## Overview
ForeverTicker (`foreverticker.com`) is a free, ad-free, tracker-free quantitative market terminal, crafting/leveling solver, WoW Lua addon, and Windows system-tray companion for *World of Warcraft: Forever*.
- **Host:** `dbhomeserver` (bare-metal Ubuntu 24.04 LTS, user `bhhurdler1`, project path `/root/foreverticker`, Python venv at `/root/foreverticker/venv`).
- **Services:** `foreverticker-web.service` (`uvicorn api:app --host 0.0.0.0 --port 8484 --no-access-log`) behind `cloudflared-foreverticker.service`.
- **Database:** `/root/foreverticker/foreverticker.db` (SQLite with WAL mode). Active populated data is on `house_id = 110` (`US PvP • Alliance`), not `113`.

## Tech Stack & Key Files
- **Backend / API / Solvers (Python):** `api.py`, `collector.py`, `addon_feed.py`, `crowd.py`, `leveling.py` (plus data/recipe sync scripts).
- **Frontend (HTML/CSS/JS):** `static/index.html` (Market Terminal, Crafting Profits, Enchant Costs, Leveling Guide, `/transparency`).
- **WoW Addon (Lua):** `addon/Core.lua` (SavedVariables, tooltips, AH loss-prevention guard, Blizzard UI policy compliant—no memory reading or automation).
- **Windows Companion (C# / .NET Framework 4.8):** `addon/ForeverTickerApp.cs`, built via GitHub Actions (`.github/workflows/release.yml`) with SLSA build provenance.

## Operational Rules & Gotchas
1. Always compile-check Python changes with `/root/foreverticker/venv/bin/python -m py_compile <file>.py` before restarting `foreverticker-web.service`.
2. Restart the live API after backend/UI edits using `systemctl restart foreverticker-web.service` (not `foreverticker.service`).
3. Keep `addon/ForeverTickerApp.cs` helpers (`AllowedHosts`, `EnsureAllowedHttpsUrl`, `EnsureSafeAddonFile`) inside the enclosing companion class scope—not nested inside `LuaSavedVarsParser`—and escape C# strings/regexes carefully.
4. Respect Blizzard UI Add-On Policy and keep licensing/privacy guarantees intact (zero PII, zero login, noncommercial backend protection).

## Current State & Open Tasks
- Fixed `NameError` in `api.py` (`get_bnet_token()` and `Path` import in `_load_dotenv_if_present()`); `/api/ticker/110/9885?days=2` returns `HTTP 200` with live tick data.
- **Pending:**
  1. Default `currentHouseId` to `110` in `static/index.html` and ensure items with no rows on a house clear stale panels cleanly.
  2. Make Leveling Guide bracket recipes, materials, and shopping-list rows clickable via `openItem(id)` (with name lookup fallback via `/api/items?q=`).
  3. Add a Disenchant (DE) Shuffle Expected Value & Safe Profit calculator using live AH prices (after 5% AH cut) and configurable batch size (default `25` items).
  4. Fix `ForeverTickerApp.cs` scoping and re-push tag `v0.1.0-alpha.58` so `release.yml` builds cleanly.
