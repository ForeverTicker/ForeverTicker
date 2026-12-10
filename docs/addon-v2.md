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
