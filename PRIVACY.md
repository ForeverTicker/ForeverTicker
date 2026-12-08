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

> The v2 addon is being rebuilt. This section describes how sharing works in the current addon; it will be updated, field by field, before the v2 addon ships.

Sharing is **off by default**. There is one switch, shown once in a first-time prompt and always in `/ft` (`shareData` in SavedVariables). Nothing leaves your PC unless it is on **and** the companion app (`ForeverTicker.exe`) is running.

When it is on, the companion uploads these, and only these:

| What | Exactly what is sent | Why, and what we do with it |
|---|---|---|
| AH prices you scan | Item ID, lowest price, typical (5th-cheapest) price, quantity listed, scan time | Live prices between Blizzard's hourly snapshots; combined across players (medians) into 15-minute, 24h, 3d, 7d and 30d prices. |
| Your AH buys, sales and posts | Buy / sell / post, item ID, quantity, price per unit, total, 5% AH cut, amount received, time | Real sale prices and the "sold per day" sell rate: profit after the AH cut, slow-seller warnings, and how many crafts the leveling guide expects you can resell. |
| Items you sell to vendors | Item ID, quantity, vendor sell price per unit, time | The **vendor rate**: units of each item vendored per day on a realm, next to the AH sell rate. Shows supply leaving the game, which items aren't worth posting, and confirms WoW Forever vendor prices. |
| Disenchant results | Disenchanted item ID, materials received and quantities, time | Real WoW Forever disenchant odds, replacing the Classic stand-in odds. |
| Recipe colors at your skill | Profession, your skill number, recipe name, output item ID, color, time | Skill-up ranges for the leveling guide (Blizzard doesn't publish them for WoW Forever). |
| Trainer windows | Profession, recipe name, skill needed, training cost, time | Which recipes are trainer-taught and their fees. |
| Vendor windows | Item ID, price, stack size, limited-stock flag, time | Which reagents vendors sell and for how much. |

Every upload also includes the realm/faction ID (prices differ by realm) and the companion's version number.

**Never sent or stored:** character, guild or account names, BattleTag, gold balance, inventory or bank, chat, your location in the world, NPC or player names, Windows username or paths, or your IP address.

The addon only reads windows you open yourself. It never clicks, buys, sells or trains anything, and the companion never reads WoW memory or injects code; it only reads `SavedVariables\ForeverTicker.lua` and writes files inside `Interface\AddOns\ForeverTicker\`.

## 4. How Uploads Stay Anonymous
- **No IDs:** no account, install ID or login exists.
- **Daily tag:** to rate-limit uploads and count how many *different* players reported something, each upload is tagged with a one-way hash of the connecting IP and a random secret key. The key exists only in server memory, is replaced every day and on every restart, and is never written to disk. After it's replaced, nobody (including us) can link a tag to an IP or to another day's uploads. Raw IP addresses are never stored.
- **Aggregates only:** the site and addon show medians, counts and rates across players, never one player's rows. Implausible values and prices far from the live AH are discarded.
- **Retention:** raw AH scans and vendor sales 35 days; trades, disenchant results and game facts are kept as long-term market history.
- **Turning sharing off** stops uploads and deletes everything still queued on your PC. Past uploads can't be found or deleted per player, because nothing links them to you.
