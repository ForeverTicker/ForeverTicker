# ForeverTicker v2: Agent Context & Engineering Guide

ForeverTicker is a free, ad-free, tracker-free market tool for *World of Warcraft: Forever*.
This is ForeverTicker v2, which replaced v1 on foreverticker.com on 2026-12-17. Everything lives on `main`: the code, releases (tags `v2.x.y`) and what the server deploys. v1's last code is in the history and the `v0.1.0-alpha.*` tags.

## Layout
- `sql/schema.sql`: PostgreSQL 18 + TimescaleDB (Apache edition: hypertables only, no compression or retention policies). Schemas `game`, `market`, `crowd`, `calc`, `ops`. Money is copper in BIGINT.
- `sql/retention.sql`: nightly cleanup (drop old hourly chunks), run from the postgres crontab.
- `server/collect.py`: Blizzard AH snapshots for all 24 houses every 10 minutes (`ft-collector.timer`), writes `market.*`. Also follows each listing between snapshots (`market.listing_live`) and records what sold or expired (`market.sale_daily`).
- `server/engine.py`: pricing engine 5 minutes after each collector run (`ft-engine.timer`): `calc.item_value`, `calc.item_trend`, `calc.craft`.
- `server/gamesync.py`: daily WoW: Forever items, professions, recipes, patterns (`ft-gamesync.timer`, 05:20 UTC); logs what each patch added.
- `server/backup.sh`: nightly restic backup to Cloudflare R2.
- `server/import_skill_curves.py`: recipe skill colours from the WoW: Forever client's SkillLineAbility + SpellName tables (export from wago.tools for the Forever build). Run after a new game build.
- `server/import_recipe_sources.py`: learn levels and pattern sources (trainer / vendor / drop / quest) from Warcraft Wiki's Forever pattern pages (CC BY-SA 4.0, credited on the legal page).
- `server/import_vendor_items.py`: which recipe materials vendors sell (wiki intro says so AND its price matches Blizzard's Forever buy price), into `game.vendor_item`; runs after each daily sync for new items.
- `server/recipe_watch.py`: recipe changes reach the site when they go LIVE (`ft-recipewatch.timer`, every 15 minutes, role `ftapp`): reads Blizzard's hotfix thread (`game.hotfix_source`) and stores recipe lines as announcements only, re-reads Blizzard's recipe data when something is announced or pending (else hourly), applies materials 2+ Floor players' profession windows agree on, marks announcements live, optionally posts to Discord (`FT_DISCORD_WEBHOOK`). Rules in `web/recipechange.py`, which `gamesync.py` uses too so Blizzard's lagging data can't undo a change players already see in game.
- `server/floor_ingest.py`: files ForeverTicker Floor uploads (`ft-floor.timer`, every 5 minutes, role `ftapp`): takes what the site queued in `crowd.inbox`, checks every row with `web/floor.py`, writes the crowd tables, deletes the inbox row.
- `sql/migrations/`: schema changes in order; run each by hand once, as postgres. New tables need grants for `ftapp` (collector, engine, gamesync) and `ftweb` (site); 005 sets default privileges so tables postgres creates get them.
- `web/leveling.py`: leveling routes (flat / recover), from engine craft costs and client skill colours.
- `web/disenchant.py`: disenchant odds (Classic 1.12 tables by item level, which Forever players report match; unconfirmed until logged from the Floor) and expected value / batch-risk math for the item page and the Enchanting calculator.
- `web/consumes.py`: Raid Consumes tab: a list's cost bought off the AH now (walking real listings in `market.depth_latest`) vs crafted with every material bought now (needs added up across the list), using the engine's own recipe choices.
- `web/profits.py`: the Crafts tab's top 20 per profession (50s+ on the first post, still positive after a repost, sells on 55%+ of posts).
- `web/recipechange.py`: one set of rules for every recipe change (API sync, Floor consensus, hotfix-note parsing, change log `game.recipe_change`); `/api/changes` and the "What changed" box read it.
- `web/addondata.py`: the addon's per-realm `Data.lua` (format 2), served at `/api/addon/{house}.lua` and written into the addon folder by the companion app.
- `web/floorlive.py`: the Floor's live layer (pure rules): a trusted full scan newer than Blizzard's snapshot becomes live prices in `calc.live_price`; big moves need two installs; scans are graded against Blizzard's next snapshot (`crowd.scan_check`, install trust). `server/floor_ingest.py` applies it; `/api/live/{house}.lua` serves it (the app writes it to `ForeverTicker_Data/Live.lua` every 2 minutes) and `/api/floor/stats` reports it. Live prices are only ever "right now" numbers: never market value, averages, trends or craft costs.
- `web/floor.py`: the companion app's upload format and every check on it (pure). `/api/floor/upload` only queues into `crowd.inbox`, the one table the site may write (INSERT); the random install ID is the only tag, never an IP.
- `app/`: the ForeverTicker Floor Windows app (C#, .NET Framework 4.8, `app/build.sh` builds it with Mono's `mcs`): downloads `Data.lua`, uploads what the player shares (format 1) with a random install ID, optional Start with Windows (HKCU Run key). Tested by `tests/test_app.py`.
- `web/api.py` + `web/static/`: the website, FastAPI on `127.0.0.1:8080` behind a Cloudflare Tunnel, read-only DB role `ftweb`.
- `deploy/install.sh`: copies everything into `/opt/foreverticker` and restarts the site. Schema changes are run by hand.

## Rules
1. **No TSM, ever.** No TradeSkillMaster data, feeds, strings or attribution. Every price, average and trend is calculated here from Blizzard data or opted-in player data.
2. **Privacy:** no visitor logs, no IPs (raw or hashed), no analytics, no cookies, no third-party requests from the browser (icons are cached and served by `web/api.py`). Any new data the addon shares must be listed in `PRIVACY.md` in the same change.
3. **Strict CSP:** no inline `<script>`, `style=` or `on*=` attributes. Escape every API string with `esc()` before writing it to `innerHTML`.
4. **Blizzard data comes from WoW: Forever namespaces** (`static-forever-*`, `dynamic-forever-*`). Some items differ between Classic and Forever (e.g. Bronze Axe quality). `gamesync.py` currently fills items missing from Forever's list from Classic Era and marks them `meta.source = 'classic1x'`; treat those as unverified until the addon confirms them in game.
5. **What Blizzard doesn't publish comes from WoW: Forever players, never guessed:** skill-up colours, trainer costs, vendor prices, disenchant odds, cooldowns, AH rules. Values from research are stored as unconfirmed until observed.
6. **Never guess a number.** If a reagent has no usable price, skip the craft. If a change can't be measured yet (7-day change before 7 days of data), it is NULL.
7. **Craft math lives in `server/engine.py` only.** A crafter only makes intermediates with their own profession; cooldown recipes never supply reagents in bulk. The one exception is `web/crafthistory.py`, which re-prices the engine's own material choices (`calc.craft.mats`) at past hours for the chart's craft-cost line; it never chooses materials itself. The other is `web/consumes.py`, whose right-now prices (Raid Consumes, and the "right now (as of the last scan)" cost shown beside every typical 3-day craft cost: item page, Crafts, Top Profits, Enchants, the disenchant craft list and the leveling shopping list) may buy a part the engine crafts when the current listings are cheaper; it never adds a recipe, vendor or profession the engine didn't choose.
8. Run `python -m pytest -q tests` before pushing. Leveling logic is tested through `leveling.plan()` (pure, no database).
9. Commit to `main` (short-lived branches for bigger changes are fine; merge them back with a merge commit). Releases are built from `main`.
