# ForeverTicker Privacy Policy

ForeverTicker collects as little data as possible. There are no ads, no third-party analytics, and no user accounts or registration required.

## 1. Market Data Sources
- **Scheduled External Feeds:** Server economy baselines are populated at intervals using the official **Blizzard Auction House API** and **TradeSkillMaster (TSM)** pricing feeds.
- **Opt-In Community Crowd Data:** When players explicitly enable sharing, anonymized AH scan snapshots and realized buy/sold trade prices supplement those scheduled dumps to provide fresher market data between external intervals. Players can separately opt in to sharing **disenchant results** (which item was disenchanted and which enchanting materials it gave), used only to make disenchant odds accurate for WoW Forever. A third, separate opt-in shares **WoW Forever game data** that Blizzard doesn't publish: each recipe's difficulty color at your current profession skill, which recipes a profession trainer teaches (skill needed and training cost), and which items a vendor sells (price and whether stock is limited). It's used only to make leveling guides and crafting costs accurate for WoW Forever.

## 2. Website (`foreverticker.com`)
- **Stored:** First-party request logs for visitor counts, the "Trending" bar, and abuse prevention: time, page path and query, house/item viewed, and browser user agent. Instead of your IP address, each row stores a hash of your IP mixed with a secret salt and the current date, so the same visitor can't be linked across days and the IP can't be recovered from the logs. These logs are deleted after 30 days. Cloudflare sits in front of the site for DDoS protection and caching.
- **Not collected:** No advertising cookies, cross-site tracking, registration profiles, or data selling.

## 3. WoW AddOn (`ForeverTicker`)
- Local AH scan prices and tooltip settings stay on your PC inside `WTF\Account\<ACCOUNT>\SavedVariables\ForeverTicker.lua`.
- **Crowd sharing is OFF by default** (`shareScans = false`, `shareTrades = false`, `shareDisenchants = false`). Nothing leaves your PC unless you explicitly opt in inside `/ft` and run the companion app.

## 4. Optional Companion App (`ForeverTicker.exe`)
- **File access:** Only reads `SavedVariables\ForeverTicker.lua` (when opt-in sharing is ON) and writes `Data.lua`, `Core.lua`, `ForeverTicker.toc`, and `icon.tga` inside `Interface\AddOns\ForeverTicker\`.
- **Sent when opt-in sharing is ON:** Realm/faction ID, scan timestamp, item IDs, lowest/median copper prices, quantities, and (if enabled) realized buy/sold trade copper totals, and (if disenchant sharing is enabled) cast timestamp, the disenchanted item's ID, and the enchanting material IDs + quantities received, and (if game-data sharing is enabled) profession name, your skill number in it, recipe names and their colors, trainer recipe names with skill requirement and cost, and vendor item IDs with price, stack size and a limited-stock flag. No character names, guilds, locations, NPC names, or loot from any other source.
- **NEVER sent:** BattleTags, account names, character names, guild names, chat logs, inventory, gold balances, or Windows usernames/paths.

## 5. Abuse Prevention
To prevent spam or price poisoning, crowd uploads are rate-limited using a one-way hash of the connecting IP mixed with a random secret that exists only in server memory and is replaced every day, so stored hashes can't be reversed. Raw IP addresses are never stored with market rows. Crowd prices shown to players are medians across at least two contributors, and uploads far from the official Blizzard AH price are discarded.
