# ForeverTicker Floor (v2 addon): spec

The v2 addon lives in `addon/ForeverTicker/` (the folder name stays `ForeverTicker`
so the app and players' saved settings keep working). It is v1's tested code
(on `main`), ported: no TSM data, names or strings anywhere (AGENTS.md rule 1),
prices only from ForeverTicker's own Blizzard-based numbers and the player's own scans.

## Files

| File | What it does |
| --- | --- |
| `ForeverTicker.toc` | Interface 16001 (WoW: Forever), title "ForeverTicker Floor", load order |
| `Data.lua` | Placeholder; the app replaces it with `/api/addon/{house}.lua` (format 2, `web/addondata.py`) |
| `Util.lua` | Saved settings and defaults, the one sharing switch, money and age formatting |
| `Prices.lua` | Reads Data.lua; market price, disenchant value (Arcane Salvager option), sell rate, Loss Guard floor |
| `Tooltip.lua` | The tooltip below, its hooks and the Shift redraw |
| `Scan.lua` | Your own full AH snapshot (modern `ReplicateItems` or classic `QueryAuctionItems`) |
| `Guard.lua` | Loss Guard: blocks a post below the floor after the 5% cut; Shift overrides |
| `Floor.lua` | What opted-in players record, in upload format 1 row shapes (`web/floor.py`) |
| `UI.lua` | Sharing question, `/ft` settings, AH tab/button, minimap button |
| `Core.lua` | Start-up, v1 save migration, events, slash commands |

Tested in real Lua 5.1 by `tests/test_addon_lua.py`: the price fixture is written by
`web/addondata.py` and every row the addon records is run through `web/floor.py`.

## Saved settings and the app

`ForeverTickerDB` (account-wide): `shareData` (nil until asked), `localScan`
(`ts`, `items[id] = {min, p5, qty}`), `floor` (`scanAt` plus the lists `trades`,
`disenchants`, `skills`, `trainers`, `vendors`, `vendorSales`, each row already in
upload format 1), `addonVersion`, `floorFormat`. The app reads this file from
`WTF\Account\*\SavedVariables\ForeverTicker.lua`; it can't write it (WoW does on
logout), so it remembers the newest row time it uploaded per list and the server
de-duplicates trades and disenchants. The addon drops rows older than 29 days.

## Tooltip

Shown under a `ForeverTicker` header on any item tooltip (bags, bank, AH, loot,
links, action bar), via `TooltipDataProcessor` where available, with the v1 hooks
as fallback.

### Stack count

The stack under the cursor (bag slot, AH row, loot slot, mail, trade) gives the
count `n`. v1's `getTooltipStackCount` does this; port it. Single items: `n = 1`.

### Lines

| Line | Normal | Shift held |
| --- | --- | --- |
| Header | `ForeverTicker` | `ForeverTicker (x4 stack)` when `n > 1` |
| Market value | per item, e.g. `Market  1g 20s` | whole stack, e.g. `Market x4  4g 80s`, then `(1g 20s each)` |
| Vendor sell | per item, e.g. `Vendor  10s` | whole stack, e.g. `Vendor x4  40s` |
| Region average | hidden | whole stack, like Market |
| Hint | `Shift: stack prices` when `n > 1` | hidden |

- Vendor sell price comes from the game (`GetItemInfo`'s `sellPrice`), never the
  server, so it is always right and works with no data file. Items that can't be
  sold to a vendor (`sellPrice == 0`) show no Vendor line.
- Shift re-renders the open tooltip on press and release (v1 did this with a
  `MODIFIER_STATE_CHANGED` handler; port it).
- Each line can be turned off in the options panel; the Shift behaviour can be
  switched to "always show stack prices".
- Money is formatted with gold/silver/copper icons, dropping zero parts
  (`4g 80s`, not `4g 80s 0c`).

## Floor (in-game checks)

Later in this file: what the addon records for "Verified from the Floor" (vendor
buy prices, recipe skill colours, trainer costs, cooldowns, deposits), and the
privacy rules for sharing it. Nothing is shared until that section exists and
PRIVACY.md lists it.

## The Windows app (app/)

`app/ForeverTicker/` holds the ForeverTicker Floor app: `App.cs` (window, tray, sync, signed self-update,
Start with Windows), `SavedVars.cs` (a Lua table parser for SavedVariables) and `Floor.cs` (builds the
format 1 upload). Build with `app/build.sh` (Mono `mcs` against the .NET Framework 4.8 reference assemblies;
the output runs on any Windows 10/11 PC with nothing to install).

- Every 10/30/60 minutes, or when WoW rewrites its saved data (logout, /reload), it uploads first, then
  downloads `/api/addon/{house}.lua` beside the old `Data.lua`, checks it is format 2, and swaps it in.
- Uploads only when sharing is on in game (`shareData`) and in the app. Only rows newer than the last
  accepted upload are sent (`mark_*` in `%APPDATA%\ForeverTicker\floor.ini`); the scan is sent once per
  `floor.scanAt`. The install ID is a random UUID v4 made on first run.
- Start with Windows writes `"...\ForeverTickerFloor.exe" --tray` to
  `HKCU\Software\Microsoft\Windows\CurrentVersion\Run` (value `ForeverTicker Floor`); `--tray` starts hidden.
- Keeps v1's realm and folder choices (`config.ini`) on first run. It only writes inside
  `Interface\AddOns\ForeverTicker\`, and only reads WoW: Forever's `_forever_` WTF folder.
- Self-update and addon updates need a GitHub release with a signed `SHA256SUMS.txt`; the release key is
  stamped into `ReleaseVerifier.PublicModulusHex` by the release build. Until then both stay off.


## The ForeverTicker window and bar (2.1)

- `Theme.lua`: four colour themes (Midnight, Ember, Grove, Parchment) and the shared widgets (panel, text, button,
  check, edit box, scrolling list). Everything built with them re-colours when the theme changes.
- `Chars.lua`: per character (saved, never uploaded): professions and skill (skill list + profession windows),
  recipes known (marked whenever a profession window is open, sharing or not), raid kit. Recipe maths for the
  window and the bar: cost per item, profit after the AH cut, skill-up colour at your skill, next skill-up.
- `Window.lua`: `/ft` or the minimap button. Sidebar: Home, Prices (search by name from Data.lua `names`),
  Crafting (your professions' recipes by profit, coloured by skill-up), Raid Consumes (kits, want / have / need,
  buy vs craft), Disenchant (your bags: disenchant, sell or vendor), The Floor, Settings. A welcome page on first open.
- `Bar.lua`: follows what you're doing: AH (scan, raid shopping list with Search buttons, what to post),
  profession window (next skill-up and what you're missing, best profit you know), vendor (what it sells that you
  need, grey items), mailbox (sold / came back). Modes: when useful (default), always, hidden.
- Data.lua gained optional `names`, `profs` and `recipes` (web/addondata.py); older addons ignore them.
- Tested by `tests/lua/scenario_window.lua`.
