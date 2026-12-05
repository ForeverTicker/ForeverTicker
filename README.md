# ForeverTicker

**A quantitative market terminal and real-time crafting engine for World of Warcraft.**

Most Auction House websites and addons stop at the surface: they show you a snapshot of current buyouts, maybe a rolling average, and leave you to open a calculator or spreadsheet to figure out what is actually profitable.

**ForeverTicker was inspired by modern stock market terminals.** Instead of dumping raw listing tables on you, our backend crunches the numbers across every profession, vendor, and market tier so you get actionable net-profit math in-game and on the web—instantly, with zero ads, zero tracking, zero registration, and 100% free.

---

### Why ForeverTicker Exists

Every version of World of Warcraft has suffered from the same economy problem: players have access to listing prices, but almost no access to **real market intelligence**.

If you want to know whether crafting a raid consumable, smelting a bar, or flipping a reagent actually makes gold, you normally have to manually account for:
- Multi-yield recipes and proc averages
- Sub-component craft vs. buy trees (is it cheaper to buy the bolt of cloth, or buy the raw cloth and weave it yourself?)
- NPC vendor price floors and limited-supply vendor arbitrage
- The 5% Auction House cut and deposit costs
- Thin-market manipulation vs. genuine historical liquidity

ForeverTicker does all of that math automatically on the backend and delivers it straight to your browser at **[foreverticker.com](https://foreverticker.com)** and directly into your WoW item tooltips.

---

### Data Sources & The Vision for a Live Market Feed

Transparency includes being upfront about where our numbers come from today—and where we are taking them:

- **Current Baseline (Blizzard API & TSM Data):** Right now, ForeverTicker populates server economy baselines using scheduled data pulls from the **Blizzard Auction House API** and **TradeSkillMaster (TSM)** price feeds. Because those external feeds only publish snapshots at fixed intervals, there is always a natural delay between dumps—especially during fast-moving raid nights or reset windows.
- **The End Goal (Opt-In Crowdsourced Live Data):** When enough players opt in to sharing anonymized Auction House scan and buy/sold trade data through the addon and companion app, ForeverTicker can bridge the gap between official API dumps and deliver a much closer-to-live market feed—still completely free, ad-free, tracker-free, and with no account registration required.

---

### The Architecture: Three Components, One Ecosystem

1. **The Market Terminal ([foreverticker.com](https://foreverticker.com))**
   A fast, dark-mode financial terminal for Azeroth. Look up price history, market depth, crafting margins, and arbitrage opportunities without account walls, banner ads, or tracking scripts.
2. **The Standalone WoW AddOn (`ForeverTicker`)**
   Injects clean, readable market data directly into your item tooltips—displaying market values, exact batch-yield craft costs, `Shift`-key reagent breakdowns, and an Auction House listing loss-guard so you never accidentally post below vendor or material cost. **Works 100% standalone** using your own local AH scans even if you never install the companion app.
3. **The Optional Windows Companion (`ForeverTicker.exe`)**
   A lightweight system-tray utility that automatically syncs fresh `Data.lua` market snapshots into your `Interface\AddOns\ForeverTicker` folder. If—and only if—you explicitly opt in via `/ft`, it also contributes anonymized AH scan and trade prices back to the community data pool.

---

---

### About the Builder

ForeverTicker is built and maintained by a longtime World of Warcraft player (currently leveling and gearing an Enhancement Shaman with Leatherworking/Skinning on WoW: Forever) with a background in Tier 3 network troubleshooting and Linux server administration. Tired of bouncing between outdated spreadsheets and ad-heavy AH sites just to figure out whether a craft was profitable, I built the quantitative backend and self-hosted infrastructure I always wished existed—and decided to keep it free and open for everyone else on the realm.

---

### Current Status & Public Roadmap

ForeverTicker is in active **alpha development**. We believe in being upfront about what is already working, what is actively being stress-tested for bugs, and where the platform is heading next.

#### In Active Testing (Feedback & Bug Reports Welcome)
- **Live-Priced Profession Leveling:** The backend solver and groundwork are complete—calculating the cheapest real-time leveling path using live Auction House material prices rather than static, outdated guide lists. We are currently testing edge cases across professions to catch recipe-rank, vendor-item, and skill-up bracket bugs before calling it done.
- **Crowd Scan & Trade Aggregation:** Opt-in upload and backend median/outlier filtering are live and currently being tuned as more realm snapshots come in.
- **Multi-Yield Crafting & Tooltip Loss-Guard:** Live in both the web terminal and standalone addon, with ongoing refinements to sub-component craft-vs-buy trees.

#### Planned Roadmap (Built Around What WoW Players Actually Ask For)
1. **Near-Live Crowdsourced Market Ticker:** As more players opt in to sharing anonymized AH scans and realized buy/sold trades, shift from periodic Blizzard API / TSM intervals to a continuous, community-powered live feed.
2. **Real Sales Velocity & Liquidity Ratings:** Use opt-in realized trade data to show how fast an item actually sells per day—so you know whether a "500% profit" craft is a genuine gold-maker or a dead item that will expire ten times in your mailbox.
3. **One-Click Raid Consumable & Gear Prep Calculator:** Select your class/role or paste a raid prep list to see the exact gold cost for a full raid night—automatically comparing raw material craft cost vs. finished AH buyouts.
4. **Disenchanting, Milling & Prospecting Shuffle EV:** Real-time expected value math for breaking down raw ore, herbs, and crafted greens/blues into enchanting materials or gems.
5. **Personal Gold & Trade Ledger (In-Game + Web):** Track your own realized profit, AH cuts, deposits, and per-item margins across alts—stored locally by default, with optional sync to your personal terminal view.
6. **Smart Watchlists & Deal Alerts:** Flag abnormal market dips, vendor-floor arbitrage, and raid-night price spikes without needing complex TSM operation strings.
7. **Multi-Version & Multi-Realm Expansion:** Expand the same zero-config, ad-free quantitative terminal across Classic, Burning Crusade, and Retail realms as the crowdsourced pipeline matures.

### Radical Transparency: How & Why This Was Built

I am building ForeverTicker as an independent hobby project with a single goal: to give everyday players and raiders a genuinely free, ad-free, all-in-one economy tool that rivals paid or ad-heavy platforms.

Because trust is earned—especially when asking players to run a Windows companion executable—here is the unfiltered truth about how this project is made:

#### 1. Full Disclosure on AI Usage (And Why I Used It)
ForeverTicker spans **roughly 10,000 lines of production code across four completely different tech stacks**: a Python/FastAPI backend and economic solver, a JavaScript market-terminal frontend, a sandboxed WoW Lua addon, and a C#/.NET Windows system-tray companion app.

In real-world software engineering, a solo developer working an 8-hour day averages roughly 55–100 tested, production-ready lines of code per day once you factor in architecture, API research, debugging, and switching between four languages. Building a multi-stack platform of this size entirely by hand would take roughly **95 to 174 full 8-hour workdays (5 to 8 months of full-time coding)**—or well over a year working nights and weekends around a day job.

Using AI coding tools as an engineering co-pilot is what made it possible for one player to build and ship an entire end-to-end market terminal, addon, and companion ecosystem on personal time—and keep it **100% free** without subscriptions, registration walls, or ads.

There is a lot of understandable skepticism toward AI-assisted projects in the gaming community—nobody wants buggy, unmaintained "vibe-coded" abandonware or black-box executables. Here is where ForeverTicker draws the line:
- **Human Architecture & Ownership:** I design the economic models, data pipelines, and features, test every single build on my own characters in-game, maintain the server infrastructure myself, and take 100% personal responsibility for every bug and update.
- **Inspectable Client Code:** Every line of code that runs on your computer (`addon/Core.lua` and `addon/ForeverTickerApp.cs`) is published openly in this repository.
- **Zero-Trust Binary Builds:** `ForeverTicker.exe` is never compiled on my personal machine or my server. Every official release is built from scratch on GitHub's public `windows-latest` runners directly from this repository's source code, complete with SHA-256 checksums, a signed checksum file, and cryptographic Sigstore build provenance attestations. The website's download button and the companion's self-updater both pull from GitHub Releases, and the updater refuses any file that isn't in the signed checksum list.

#### 2. Strict Blizzard UI Add-On Policy Compliance
ForeverTicker is engineered to be 100% compliant with Blizzard's UI Add-On Development Policy:
- **Forever Free:** No paid tiers, no locked "pro" features, no ads, no registration walls, and zero in-game donation or Patreon prompts.
- **Unobfuscated Code:** Clean, human-readable Lua source.
- **Zero Memory or Input Touching:** `ForeverTicker.exe` **never** reads WoW process memory, injects DLLs, hooks DirectX/graphics, or automates in-game actions. It strictly reads `SavedVariables\ForeverTicker.lua` and writes plain `.lua` data files inside `Interface\AddOns\ForeverTicker`.

#### 3. Zero Tracking & Opt-In Data Sharing
- **No Third-Party Analytics or Trackers:** No Google Analytics, no Meta pixels, no third-party ad networks. The server keeps its own request logs with salted, daily-rotating IP hashes for 30 days (see [PRIVACY.md](PRIVACY.md)).
- **Off by Default, One Switch:** All community sharing (AH scans, your AH buys/sales, vendor sales, disenchant results, recipe colors, trainer and vendor lists) sits behind one switch (`shareData`), off by default. Nothing leaves your PC unless you deliberately turn it on. Every field, and why it's collected, is listed in [PRIVACY.md](PRIVACY.md) and at foreverticker.com/transparency.
- **Zero Personal Data:** BattleTags, character names, account names, guild rosters, gold balances, and local Windows folder paths are never collected or transmitted.

---

### Verify `ForeverTicker.exe` Before Running

Never trust—always verify. Before running any release of `ForeverTicker.exe`, you can mathematically prove that the binary matches the exact public source code in this repository:

~~powershell
# 1. Verify the SHA-256 checksum against SHA256SUMS.txt on the Releases page
Get-FileHash .\ForeverTicker.exe -Algorithm SHA256

# 2. Verify the cryptographic GitHub Build Provenance Attestation (requires GitHub CLI)
gh attestation verify .\ForeverTicker.exe -R ForeverTicker/ForeverTicker
~~

---

### Licensing & Project Governance

ForeverTicker is governed under the **[PolyForm Noncommercial License 1.0.0](LICENSE)**.
- **For Players:** Free to download, inspect, and use for personal gameplay forever.
- **For Commercial Entities:** You may not repackage, host, sell, or monetize ForeverTicker (including ad-supported clones or paid bundles). All core development and economic modeling are maintained in-house to keep the platform fast, cohesive, and free from commercial bloat.

See [PRIVACY.md](PRIVACY.md) and [SECURITY.md](SECURITY.md) for full technical details on network boundaries, data handling, and vulnerability reporting.
