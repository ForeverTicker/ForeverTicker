# ForeverTicker Privacy Policy

ForeverTicker collects as little data as possible. There are no ads, no third-party analytics, and no user accounts required.

## 1. Website (`foreverticker.com`)
- **Stored:** Standard web server access logs (rotated routinely) for uptime and abuse prevention. Cloudflare sits in front of the site for DDoS protection and caching.
- **Not collected:** No advertising cookies, cross-site tracking, or data selling.

## 2. WoW AddOn (`ForeverTicker`)
- Local AH scan prices and tooltip settings stay on your PC inside `WTF\Account\<ACCOUNT>\SavedVariables\ForeverTicker.lua`.
- **Crowd sharing is OFF by default** (`shareScans = false`, `shareTrades = false`). Nothing leaves your PC unless you explicitly opt in inside `/ft` and run the companion app.

## 3. Optional Companion App (`ForeverTicker.exe`)
- **File access:** Only reads `SavedVariables\ForeverTicker.lua` (when opt-in sharing is ON) and writes `Data.lua`, `Core.lua`, `ForeverTicker.toc`, and `icon.tga` inside `Interface\AddOns\ForeverTicker\`.
- **Sent when opt-in sharing is ON:** Realm/faction ID, scan timestamp, item IDs, lowest/median copper prices, quantities, and (if enabled) realized trade copper totals.
- **NEVER sent:** BattleTags, account names, character names, guild names, chat logs, inventory, gold balances, or Windows usernames/paths.

## 4. Abuse Prevention
To prevent spam or price poisoning, crowd uploads are rate-limited using a short-lived, daily-salted one-way hash of the connecting IP. Raw IP addresses are not tied to market rows.
