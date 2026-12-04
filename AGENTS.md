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
   - Icons must be `render.worldofwarcraft.com/forever-us/...`; `seed_icons.py` refetches anything else and `get_or_fetch_icon` treats non-Forever URLs as stale.
   - Every recipe surface (Leveling Guide, `/api/crafts`, item-screen recipes, addon feed) filters with `forever_data.forever_recipe_filter`: hide a recipe if its output **or any reagent** is `forever_404`. Blizzard's Forever profession tree still contains a "SEASON OF DISCOVERY" tier; don't filter by category name, filter by item existence. Run `backfill_item_meta.py` after recipe syncs so new outputs/reagents get checked.
   - Companion crowd sharing only reads SavedVariables under a `_forever_` client folder (never `_classic_era_`/`_anniversary_`/`_classic_`).
6. **DE odds = Classic prior blended with logged Forever results.** The Classic 1.12 tables (Warcraft Wiki) are a prior worth `PRIOR_STRENGTH = 100` virtual DEs per (kind, iLvl band). Opt-in addon results in `crowd_de_events` are mixed in as whole outcomes with weight N/(100+N); labels/warnings switch classic → blended → forever (≥80%) automatically. Max 200 events per contributor per band. Don't hand-edit odds for Forever: let data take over.
   - **Pipeline:** `addon/Core.lua` (`shareDisenchants` opt-in, `installDisenchantLogger`: bag-target hook + `UNIT_SPELLCAST_SUCCEEDED` + loot window, enchanting mats only) → `crowdExport.disenchants` rows `{ts, srcItemId, mat, qty, ...}` → companion `LuaSavedVarsParser` (`DisenchantRow`, `last_de_ts` in config) → `POST /api/crowd/upload` `"disenchants"` → `crowd_de_events` → `disenchant.refresh_observations()` (10-min TTL).
   - `/api/disenchant/observed` shows how much data backs each band.
7. **The live crowd upload handler is in `api.py`** (`api_crowd_upload`); `crowd.py`'s routes are not registered. Contributor hashes use a RAM-only daily salt (`_crowd_contrib_hash`), never raw/unsalted IPs.
8. **`addon/Core.lua` is served live** via `/api/addon/file/Core.lua`. Companions re-download it only when `ForeverTicker.toc` changes, so bump `## Version` to ship. Syntax-check Lua before replacing it (no Lua on host: `pip install luaparser` in a scratch venv).
9. **Companion builds locally with mono:** `mcs -target:winexe -r:System.Windows.Forms.dll -r:System.Drawing.dll -out:/tmp/x.exe addon/ForeverTickerApp.cs`.
10. **Long-running DB writers must commit per row** (e.g. `backfill_item_meta.py`). Holding the SQLite write lock across many rows makes the live API wait out the 5s busy timeout. API cache writes go through `_cache_write()` (best-effort, never breaks a page).
11. When stopping a background Python job, kill the python PID itself (check with `ps -o pid,args`); `pkill -f <pattern>` also matches the shell running the command.

## Current State & Open Tasks
- Fixed `NameError` in `api.py` (`get_bnet_token()` and `Path` import in `_load_dotenv_if_present()`); `/api/ticker/110/9885?days=2` returns `HTTP 200` with live tick data.
- **Done (2026-12-04):**
  - `currentHouseId` defaults to `110`; empty-house items clear the price, margin and DE panels.
  - Leveling Guide recipes, materials, AH/Vendor pattern badges and shopping-list rows open the item via `openItem(id)`; name fallback uses `/api/search` (exact match only, else pre-fills the search box).
  - Disenchant: item-screen **Disenchant Value** card (buy vs craft basis, batch ≥10, expected net, safe profit = 10th-percentile batch at min(live, 7d avg), chance of profit, break-even / safe max buy) and the Leveling-page **DE Shuffle** calculator (default batch 25). Batch results are Monte Carlo simulated (fixed seed) because rare jackpot rolls (e.g. 0.5% Nexus Crystal) make averages misleading.
  - Item meta backfilled from `static-forever-us` for all crafted outputs (`backfill_item_meta.py`, safe to re-run).
  - Release `v0.1.0-alpha.59` (addon + companion): opt-in disenchant-result logging, server ingestion + blended odds, trade-upload fix. Companion exe deployed to `addon/ForeverTicker.exe` (sha256 `d2aaf287…`, matches GitHub release SHA256SUMS); previous exe kept at `backups/ForeverTicker.exe.pre-alpha.59`.
  - Release `v0.1.0-alpha.60`: companion auto-detects and shares crowd data only from the `_forever_` client folder; icons, recipes and reagents filtered to Forever. Exe sha256 `65122ba5…` (matches release SHA256SUMS); previous exe at `backups/ForeverTicker.exe.pre-alpha.60`.
- **Companion release procedure:** bump `CompanionVersion` in `ForeverTickerApp.cs` + `## Version` in `ForeverTicker.toc`, commit/push, push tag `vX.Y.Z-alpha.N` (CI `release.yml` builds ~1 min), download `ForeverTicker.exe` + `SHA256SUMS.txt` from the GitHub release, verify the checksum, back up and replace `addon/ForeverTicker.exe`. Companions self-update by SHA-256 against `/api/companion/version`.
- **Pending:**
  1. Forever DE odds will replace the Classic prior as results arrive. Arcane Salvager yields are not separated from normal DEs (no in-client signal identified yet).
  2. ~30 `SEASON OF DISCOVERY`-tier recipes remain visible because Blizzard's Forever API says their output and reagents exist (e.g. Enchant Weapon - Dismantle); verify in game. Most `master_recipes.learn_skill` values are a placeholder `1`.
