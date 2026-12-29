# Next release: 2.3.0-beta.9

Changes on `main` since beta.8, collected here for the release description. Clear this list after publishing.

- **Fixed: disenchants weren't being shared.** On WoW: Forever the addon often couldn't tell which item you disenchanted (the bag click isn't visible to addons, and names like "Mighty Armsplints of the Whale" can't be looked up), so the result was dropped. It now notes your bags when a Disenchant starts and takes the item that's gone when the loot arrives. If it can't be sure which item it was, it shares nothing rather than guess.
- Leveling routes are cheaper: the planner now also finds the cheapest whole route (it sees a cheaper recipe that opens later) and keeps whichever costs less. Checked against an independent search on all 24 realms: no cheaper route exists. (Arrives with your realm's price file; no reinstall needed for that part.)
- **Disenchant advice is now about sure things, not averages.** The Disenchant page (and its total) only says "Disenchant" when one disenchant beats vendoring or selling the item in at least 8 of 10 tries; otherwise it says Vendor or Sell on AH. The tooltip's Disenchant line still shows the average, and now says how often a single disenchant actually beats the alternative ("avg; beats vendor 25% of the time").
