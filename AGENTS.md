# ForeverTicker — Agent Context & Engineering Guide

## Overview
ForeverTicker (`foreverticker.com`) is a free, ad-free, tracker-free quantitative market terminal, crafting/leveling solver, WoW Lua addon, and Windows system-tray companion for *World of Warcraft: Forever*.
- **Hosting:** self-hosted Linux server; FastAPI app served by uvicorn on `127.0.0.1:8484` (`--no-proxy-headers`) behind a Cloudflare Tunnel, as `deploy/foreverticker-web.service`. See `docs/DEPLOY.md`. Host names, usernames and IPs belong in the private `.env`, never in this repo.
- **Database:** `foreverticker.db` next to `api.py` (SQLite, WAL mode). Active populated data is on `house_id = 110` (`US PvP • Alliance`).

## Tech Stack & Key Files
- **API:** `api.py` (routes, caching, analytics, addon feed), `pricing.py` (the ONE price lookup + recipe cost function used by the website and `Data.lua`), `crowd.py` (opt-in crowd uploads, median rollups, outlier clamp), `leveling.py` (leveling solver), `netutil.py` (client IP; trusts `cf-connecting-ip` only from loopback).
- **Disenchanting:** `disenchant.py` is the single source of truth for DE tables + EV/batch-risk math, used by `/api/ticker` (`disenchant` block), `/api/disenchant/table`, `/api/disenchant/{house}/item/{id}`, `/api/disenchant/{house}/calc`, and Smart-mode recovery in `leveling.py`. The UI only renders server results.
- **Data jobs:** `collector.py` (Blizzard AH snapshots → `hourly_ticks`, `latest_ticks`, `daily_ohlc`; prunes raw ticks after `TICK_RETENTION_DAYS`), `sync_tsm_direct.py`, `sync_forever_recipes.py`, `backfill_item_meta.py`, `fetch_release.py` (mirrors the signed GitHub exe for old companions).
- **Frontend:** `static/index.html` (Market Terminal, Crafting Profits, Enchant Costs, Leveling Guide, DE panels, `/transparency`). Escape every API string with `esc()` before writing it to `innerHTML`.
- **WoW Addon (Lua):** `addon/Core.lua`. Blizzard UI policy compliant — no memory reading or automation.
- **Windows Companion (C# / .NET Framework 4.8):** `addon/ForeverTickerApp.cs`. Built only by `.github/workflows/release.yml`; self-updates only from GitHub Releases after verifying the signed `SHA256SUMS.txt` (see `docs/RELEASING.md`).

## Rules
1. Run `python -m pytest -q tests` before pushing. CI runs it plus a companion compile check on every PR. Change code through pull requests, not direct pushes to `main`.
2. Craft costs: change `pricing.py`, never re-implement cost math in a route or in the `Data.lua` builder. `Core.lua` reads keyed item rows (`row.p5`, `row.rm_mv`) and positional `crafts` / `crowd` rows; keep those layouts in sync.
3. Never build or serve a locally compiled `ForeverTicker.exe`. Never fetch addon code from the data server.
4. Keep `addon/ForeverTickerApp.cs` helpers (`AllowedHosts`, `EnsureAllowedHttpsUrl`, `EnsureSafeAddonFile`) inside `MainForm`, and `ReleaseVerifier` at namespace level.
5. Respect Blizzard UI Add-On Policy and keep licensing/privacy guarantees intact (zero PII, zero login, noncommercial).
6. **Blizzard data must come from WoW Forever namespaces only** (`static-forever-us`, `dynamic-forever-us`). Do not fall back to `static-classic1x-*` (quality/class differ, e.g. Bronze Axe is Common in Classic, Uncommon in Forever) or `static-us` (retail squished iLvls). Trusted item meta has `meta_json.src == "bnet_forever"` (or `"forever_404"` = not in Forever); anything else is refetched.
   - Icons must be `render.worldofwarcraft.com/forever-us/...`; `seed_icons.py` refetches anything else and `get_or_fetch_icon` treats non-Forever URLs as stale.
   - Every recipe surface (Leveling Guide, `/api/crafts`, item-screen recipes, addon feed) filters with `forever_data.forever_recipe_filter` (in `api._recipes()` and `leveling.py`): hide a recipe if its output **or any reagent** is `forever_404`. Blizzard's Forever profession tree still contains a "SEASON OF DISCOVERY" tier; filter by item existence, not category name. Run `backfill_item_meta.py` after recipe syncs so new outputs/reagents get checked.
   - Companion crowd sharing only reads SavedVariables under a `_forever_` client folder (never `_classic_era_`/`_anniversary_`/`_classic_`).
   - `sync_forever_catalog.py` (daily, `foreverticker-catalog.timer`) upserts items, recipes, vendor prices and enchant reagents from Blizzard in short transactions and aborts a phase on partial data.
7. **DE odds = Classic prior blended with logged Forever results.** The Classic 1.12 tables (Warcraft Wiki) are a prior worth `PRIOR_STRENGTH = 100` virtual DEs per (kind, iLvl band). Opt-in addon results in `crowd_de_events` are mixed in as whole outcomes with weight N/(100+N); labels/warnings switch classic → blended → forever (≥80%) automatically. Max 200 events per contributor per band. Don't hand-edit odds for Forever: let data take over.
   - **Pipeline:** `addon/Core.lua` (`shareDisenchants` opt-in, `installDisenchantLogger`: bag-target hook + `UNIT_SPELLCAST_SUCCEEDED` + loot window, enchanting mats only) → `crowdExport.disenchants` rows `{ts, srcItemId, mat, qty, ...}` → companion `LuaSavedVarsParser` (`DisenchantRow`, `last_de_ts` in config) → `POST /api/crowd/upload` `"disenchants"` (handled in `crowd.py`) → `crowd_de_events` → `disenchant.refresh_observations()` (10-min TTL).
   - `/api/disenchant/observed` shows how much data backs each band.
8. **Leveling solver (`leveling.py`):** skill-up chance is the Classic formula (orange 100%, then (gray − skill)/(gray − yellow)); don't add floors. Reagents use live AH price with the 7-day / TSM baseline as fallback and for the overpay check. Recipes with unknown skill levels are skipped (warning `SKILL_DATA_MISSING`); patterns not found in vendor prices or the item catalog show as `Trainer?`. Smart-mode AH resale is capped by `ah_sellable_units()` (region sold/day × 7 days ÷ 8 houses); the rest is valued at DE/vendor.
   - **DE uploads** count only if every material fits the item's band or a neighbouring one (`disenchant.plausible_event`), max 25 per contributor ID per band, last 180 days.
8. **Long-running DB writers must commit per row** (e.g. `backfill_item_meta.py`). Holding the SQLite write lock across many rows makes the live API wait out the busy timeout. API cache writes go through `_cache_write()` (best-effort, never breaks a page).
9. When stopping a background Python job, kill the python PID itself (check with `ps -o pid,args`); `pkill -f <pattern>` also matches the shell running the command.

10. **Shipping addon or companion changes:** push a `vX.Y.Z-alpha.N` tag; `release.yml` stamps the version into the `.toc` and `CompanionVersion`, builds, and signs. Companions pick up `Core.lua` from the signed release zip (not from the server), and the exe via the signed `SHA256SUMS.txt`. Then run `fetch_release.py` on the server for older companions. Syntax-check Lua before tagging (`pip install luaparser` in a scratch venv).
11. **The live crowd upload handler is `crowd.py`** (`register_crowd_routes`). Contributor hashes use a RAM-only daily salt, never raw or unsalted IPs.

## Open Tasks
1. Set up the update-signing key (`docs/RELEASING.md`) and cut the first signed release; then run `fetch_release.py` on the server. (`v0.1.0-alpha.59`/`alpha.60` were released before signing existed; companions on them self-update from `/api/companion/version`.)
2. Forever DE odds will replace the Classic prior as results arrive. Arcane Salvager yields are not separated from normal DEs (no in-client signal identified yet).
3. ~30 `SEASON OF DISCOVERY`-tier recipes remain visible because Blizzard's Forever API says their output and reagents exist (e.g. Enchant Weapon - Dismantle); verify in game. Most `master_recipes.learn_skill` values are a placeholder `1`.
4. Split `static/index.html` into `app.js` + `styles.css` so the CSP can drop `'unsafe-inline'`.
5. `Data.lua` is still executable Lua served by foreverticker.com; consider signing it or moving the addon to a pure-data format.
