# ForeverTicker Floor (v2 addon): spec

The v1 addon lives on `main` (`addon/`). v2 is rebuilt from scratch: no TSM data,
names or strings anywhere (AGENTS.md rule 1), prices only from ForeverTicker's own
Blizzard-based numbers and the player's own scans.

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
