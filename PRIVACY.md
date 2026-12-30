# ForeverTicker Privacy Policy

ForeverTicker collects as little data as possible. There are no ads, no third-party analytics, and no user accounts or registration.

## 1. Market Data Sources
- **Scheduled feeds:** the official **Blizzard Auction House API** (WoW Forever namespaces), every 10 minutes. Every average, trend and craft cost on the site is calculated by ForeverTicker from that data; no other price service is used.
- **Community sharing (opt-in, one switch):** players who turn on "Share anonymous market & game data" supply what they see in game, so the market can update like a live ticker between the scheduled feeds. Section 3 lists every field.

## 2. Website (`foreverticker.com`)
- **Stored:** nothing about visitors. The server keeps no request logs, IP addresses (raw or hashed), page views, visit counts or user agents, and runs no analytics. "Biggest Movers" is built from market prices, not from what people look at.
- **No third-party requests:** item icons and charts are served from our own server, so your browser contacts no one else while you use the site.
- **Cloudflare** sits in front of the site for DDoS protection and encryption, and processes connection data under its own privacy policy; we do not receive or keep it.
- **Not collected:** advertising cookies, cross-site tracking, profiles, or data selling.

## 3. WoW AddOn and Companion App: Community Sharing

Sharing is **off by default**. There is one switch, shown once in a first-time prompt and always in `/ft` (`shareData` in SavedVariables). Nothing leaves your PC unless it is on **and** the companion app (`ForeverTickerFloor.exe`) is running.

When it is on, the companion uploads these, and only these:

| What | Exactly what is sent | Why, and what we do with it |
|---|---|---|
| AH prices you scan | Item ID, lowest price, typical (5th-cheapest) price, quantity listed, scan time | Newer prices between Blizzard's hourly snapshots: shown under **ForeverTicker** on the site and in the addon until Blizzard's next snapshot replaces them. Every scan is checked against Blizzard's data first, and big price moves need two players' scans to agree. Averages, trends and craft costs stay on Blizzard's data. |
| Your AH buys, sales and posts | Buy / sell / post, item ID, quantity, price per unit, total, 5% AH cut, amount received, time | Real sale prices and the "sold per day" sell rate: profit after the AH cut, slow-seller warnings, and how many crafts the leveling guide expects you can resell. |
| Items you sell to vendors | Item ID, quantity, vendor sell price per unit, time | The **vendor rate**: units of each item vendored per day on a realm, next to the AH sell rate. Shows supply leaving the game, which items aren't worth posting, and confirms WoW Forever vendor prices. |
| Disenchant results | Disenchanted item ID, materials received and quantities, time, and whether an Arcane Salvager was in use (yes / no / unsure) | Real WoW Forever disenchant odds, replacing the Classic stand-in odds, and the Salvager's real bonus. |
| Recipe colors at your skill | Profession, your skill number, recipe name, output item ID, color, time | Skill-up ranges for the leveling guide (Blizzard doesn't publish them for WoW Forever). |
| Trainer windows | Profession, recipe name, skill needed, training cost, time | Which recipes are trainer-taught and their fees. |
| Vendor windows | Item ID, price, stack size, limited-stock flag, time | Which reagents vendors sell and for how much. |
| What your recipes take | Profession, recipe ID or name, output item ID, each material's item ID and quantity, time. Only recipes you know, read from profession windows you open, and only again when a recipe's materials change. | Recipe changes (hotfixes) reach the site the moment players' games show them, before Blizzard's own data catches up. A change is applied only when 2 or more different players' games show the same new materials. |

Every upload also includes the realm/faction ID (prices differ by realm) and the app's and addon's version numbers.

**Never sent or stored:** character, guild or account names, BattleTag, gold balance, inventory or bank, chat, your location in the world, NPC or player names, Windows username or paths, or your IP address.

**Arcane Salvager:** when you place a Salvager while in a party or raid, your addon tells your group's ForeverTicker addons (an in-game addon message holding only "a Salvager was placed"), so their disenchants count as with it too. To notice Salvagers placed by others, the addon reads the game's combat log for that one spell while you're out of combat, and your own buffs for a camp (Lute, Salvager). Nothing from the combat log or your buffs is stored or sent, only the yes / no / unsure on each disenchant result, when sharing is on.

**Guild price answers (off by default, `guildAsk`):** when switched on in `/ft` settings and a guildie asks an item's price in guild chat, the addon shows you a ready answer in a pop-up. Nothing is sent unless you click **Reply in guild**; then your answer goes to guild chat as your own message, and your addon tells guildmates' ForeverTicker addons the item was answered (an in-game addon message to your guild holding only the item ID), so their pop-ups close. Guild chat is read only inside the game to spot the question; none of it is stored, uploaded or sent anywhere.

The addon only reads windows you open yourself. It never clicks, buys, sells or trains anything, and the companion never reads WoW memory or injects code; it only reads `SavedVariables\ForeverTicker.lua` and writes files inside `Interface\AddOns\ForeverTicker\` and `Interface\AddOns\ForeverTicker_Data\`.

## 4. How Uploads Stay Anonymous
- **One random ID, nothing else:** the companion app makes a random ID (a version-4 UUID) the first time you turn sharing on and sends it with each upload. It is not derived from your PC, account, character or network, and it is the only tag an upload carries. It lets us rate-limit uploads (at most 12 an hour), count how many *different* players reported something, and trust installs whose scans turn out right: each scan is compared with Blizzard's next snapshot, and an install's trust follows how close it was. Deleting the app's settings file makes a new ID; the old one can't be linked to it.
- **No IP addresses:** the site never reads, hashes or stores the address an upload comes from, and keeps no request logs. Uploads wait in a queue with only that random ID, the realm, the app and addon version numbers and the data in section 3, then are checked and filed by a separate job.
- **Never who:** the site and addon show prices, counts and rates, never which install reported them. A live price says how many players' scans back it, nothing more. Implausible values (impossible prices, quantities or disenchant results, times far from now, items that don't exist) are discarded row by row.
- **Retention:** raw AH scans 3 days; live prices until Blizzard's next snapshot (deleted after a day); vendor sales 35 days; trades, disenchant results and game facts are kept as long-term market history.
- **Turning sharing off** stops uploads and deletes everything still queued on your PC. Past uploads can't be tied to a person, because the random ID is all they carry.
