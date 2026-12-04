# ForeverTicker Privacy Policy

ForeverTicker collects as little data as possible. There are no ads, no third-party analytics, and no user accounts or registration required.

## 1. Market Data Sources
- **Scheduled External Feeds:** Server economy baselines are populated at intervals using the official **Blizzard Auction House API** and **TradeSkillMaster (TSM)** pricing feeds.
- **Opt-In Community Crowd Data:** When players explicitly enable sharing, anonymized AH scan snapshots and realized buy/sold trade prices supplement those scheduled dumps to provide fresher market data between external intervals. Players can separately opt in to sharing **disenchant results** (which item was disenchanted and which enchanting materials it gave), used only to make disenchant odds accurate for WoW Forever.

## 2. Website (`foreverticker.com`)
- **Stored:** Standard web server access logs (rotated routinely) for uptime and abuse prevention. Cloudflare sits in front of the site for DDoS protection and caching.
- **Not collected:** No advertising cookies, cross-site tracking, registration profiles, or data selling.

## 3. WoW AddOn (`ForeverTicker`)
- Local AH scan prices and tooltip settings stay on your PC inside `WTF\Account\<ACCOUNT>\SavedVariables\ForeverTicker.lua`.
- **Crowd sharing is OFF by default** (`shareScans = false`, `shareTrades = false`, `shareDisenchants = false`). Nothing leaves your PC unless you explicitly opt in inside `/ft` and run the companion app.

## 4. Optional Companion App (`ForeverTicker.exe`)
- **File access:** Only reads `SavedVariables\ForeverTicker.lua` (when opt-in sharing is ON) and writes `Data.lua`, `Core.lua`, `ForeverTicker.toc`, and `icon.tga` inside `Interface\AddOns\ForeverTicker\`.
- **Sent when opt-in sharing is ON:** Realm/faction ID, scan timestamp, item IDs, lowest/median copper prices, quantities, and (if enabled) realized buy/sold trade copper totals, and (if disenchant sharing is enabled) cast timestamp, the disenchanted item's ID, and the enchanting material IDs + quantities received. No character names or loot from any other source.
- **NEVER sent:** BattleTags, account names, character names, guild names, chat logs, inventory, gold balances, or Windows usernames/paths.

## 5. Abuse Prevention
To prevent spam or price poisoning, crowd uploads are rate-limited using a short-lived, daily-salted one-way hash of the connecting IP. Raw IP addresses are not tied to market rows.
