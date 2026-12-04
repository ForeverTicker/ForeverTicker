# ForeverTicker — Agent Context & Engineering Guide

## Overview
ForeverTicker (`foreverticker.com`) is a free, ad-free, tracker-free quantitative market terminal, crafting/leveling solver, WoW Lua addon, and Windows system-tray companion for *World of Warcraft: Forever*.
- **Host:** `dbhomeserver` (bare-metal Ubuntu 24.04 LTS, user `bhhurdler1`, project path `/root/foreverticker`, Python venv at `/root/foreverticker/venv`).
- **Services:** `foreverticker-web.service` (`uvicorn api:app --host 0.0.0.0 --port 8484 --no-access-log`) behind `cloudflared-foreverticker.service`.
- **Database:** `/root/foreverticker/foreverticker.db` (SQLite with WAL mode). Active populated data is on `house_id = 110` (`US PvP • Alliance`), not `113`.

## Tech Stack & Key Files
- **Backend / API / Solvers (Python):** `api.py`, `collector.py`, `addon_feed.py`, `crowd.py`, `leveling.py`, `disenchant.py` (plus data/recipe sync scripts).
- **Disenchanting:** `disenchant.py` is the single source of truth for DE tables + EV/batch-risk math, used by `/api/ticker` (`disenchant` block), `/api/disenchant/table`, `/api/disenchant/{house}/item/{id}`, `/api/disenchant/{house}/calc`, and Smart-mode recovery in `leveling.py`. The UI only renders server results.
- **Frontend (HTML/CSS/JS):** `static/index.html` (Market Terminal, Crafting Profits, Enchant Costs, Leveling Guide, `/transparency`).
- **WoW Addon (Lua):** `addon/Core.lua` (SavedVariables, tooltips, AH loss-prevention guard, Blizzard UI policy compliant—no memory reading or automation).
- **Windows Companion (C# / .NET Framework 4.8):** `addon/ForeverTickerApp.cs`, built via GitHub Actions (`.github/workflows/release.yml`) with SLSA build provenance.

## Operational Rules & Gotchas
1. Always compile-check Python changes with `/root/foreverticker/venv/bin/python -m py_compile <file>.py` before restarting `foreverticker-web.service`.
2. Restart the live API after backend/UI edits using `systemctl restart foreverticker-web.service` (not `foreverticker.service`).
3. Keep `addon/ForeverTickerApp.cs` helpers (`AllowedHosts`, `EnsureAllowedHttpsUrl`, `EnsureSafeAddonFile`) inside the enclosing companion class scope—not nested inside `LuaSavedVarsParser`—and escape C# strings/regexes carefully.
4. Respect Blizzard UI Add-On Policy and keep licensing/privacy guarantees intact (zero PII, zero login, noncommercial backend protection).
5. **Blizzard data must come from WoW Forever namespaces only** (`static-forever-us`, `dynamic-forever-us`). Do not fall back to `static-classic1x-*` (quality/class differ, e.g. Bronze Axe is Common in Classic, Uncommon in Forever) or `static-us` (retail squished iLvls). Trusted item meta has `meta_json.src == "bnet_forever"` (or `"forever_404"` = not in Forever); anything else is refetched.
6. **DE odds are provisional:** `disenchant.py` uses Classic 1.12 tables (Warcraft Wiki) because no Forever DE data source exists yet (Wowhead Forever has none; Arcane Salvager bonus not modelled). Keep the `TABLE_WARNING` shown on DE panels until the `*_BANDS` tables are replaced with verified Forever data.
7. **Long-running DB writers must commit per row** (e.g. `backfill_item_meta.py`). Holding the SQLite write lock across many rows makes the live API wait out the 5s busy timeout. API cache writes go through `_cache_write()` (best-effort, never breaks a page).
8. When stopping a background Python job, kill the python PID itself (check with `ps -o pid,args`); `pkill -f <pattern>` also matches the shell running the command.

## Current State & Open Tasks
- Fixed `NameError` in `api.py` (`get_bnet_token()` and `Path` import in `_load_dotenv_if_present()`); `/api/ticker/110/9885?days=2` returns `HTTP 200` with live tick data.
- **Done (2026-12-04):**
  - `currentHouseId` defaults to `110`; empty-house items clear the price, margin and DE panels.
  - Leveling Guide recipes, materials, AH/Vendor pattern badges and shopping-list rows open the item via `openItem(id)`; name fallback uses `/api/search` (exact match only, else pre-fills the search box).
  - Disenchant: item-screen **Disenchant Value** card (buy vs craft basis, batch ≥10, expected net, safe profit = 10th-percentile batch at min(live, 7d avg), chance of profit, break-even / safe max buy) and the Leveling-page **DE Shuffle** calculator (default batch 25). Batch results are Monte Carlo simulated (fixed seed) because rare jackpot rolls (e.g. 0.5% Nexus Crystal) make averages misleading.
  - Item meta backfilled from `static-forever-us` for all crafted outputs (`backfill_item_meta.py`, safe to re-run).
- **Pending:**
  1. Fix `ForeverTickerApp.cs` scoping and re-push tag `v0.1.0-alpha.58` so `release.yml` builds cleanly.
  2. Replace provisional Classic DE odds with verified Forever data (option: passive addon DE-result logging via loot window after a Disenchant cast).
  3. Icons in the DB still point at `render.worldofwarcraft.com/classic1x-us/...` URLs (they render fine); `seed_icons.py` now uses Forever but only fills NULL rows.
  4. ~200 `master_recipes` rows are `SEASON OF DISCOVERY` items that do not exist in Forever (`forever_404`); most `master_recipes.learn_skill` values are a placeholder `1`.
