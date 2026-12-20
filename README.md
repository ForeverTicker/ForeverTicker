# ForeverTicker

**A quantitative market terminal and real-time crafting engine for World of Warcraft.**

Most Auction House websites and addons stop at the surface: they show you a snapshot of current buyouts, maybe a rolling average, and leave you to open a calculator or spreadsheet to figure out what is actually profitable.

**ForeverTicker was inspired by modern stock market terminals.** Instead of dumping raw listing tables on you, our backend crunches the numbers across every profession, vendor, and market tier so you get actionable net-profit math in-game and on the web—instantly, with zero ads, zero tracking, zero registration, and 100% free.

---

### Why ForeverTicker Exists

I'm 42, and I've played World of Warcraft since Ahn'Qiraj opened. I raided at a high level through The Burning Crusade, Wrath of the Lich King and Cataclysm, took some long breaks, and always came back. It's low stress, and it's where I've met a lot of great people, some of whom I've since visited in other states. (Shout-out to Demonicus, who opened up his home in Florida to me and my family.)

I'm also a dad of three, and time is valuable, in the game and out of it. Thirty minutes of Auction House analysis I don't have to do is thirty minutes I can log off and spend with my kids. For someone else, it's a dungeon run, or time spent farming the very materials they were pricing. The point of ForeverTicker is to have the answer ready the moment you need it.

I'm not a finance bro, but I've always loved digging into trends and spotting deals on the stock market. That's where the ticker idea comes from: an Auction House you can read like a market, with the charts, highs and lows, and the math already done.

ForeverTicker exists because of three frustrations I've had for years.

**The big addon suites are a pain to set up.** They're powerful, but getting one working is a project of its own, and for players who've never used one, it's a wall. Good market information shouldn't need a weekend of configuration.

**Napkin math costs gold.** I always wanted to dig through the Auction House and find what I could actually make a profit on. But it was always napkin math, and more than once my napkin math was wrong and I made a big, expensive mistake. Getting it right means accounting for all of this, every time:
- Multi-yield recipes and proc averages
- Craft-or-buy trees for every material (is it cheaper to buy the bolt of cloth, or buy the cloth and weave it yourself?)
- Vendor prices and limited-supply vendor items
- The Auction House cut and deposit costs
- Thin markets that look cheap but won't fill your order

ForeverTicker does that math for you, from the latest scan, down to the copper.

**Every leveling guide is a single road.** The profession leveling guide started as a bonus, but it scratches an old itch. Every guide out there gives you one fixed route, and when the market for one of its key materials is shot, you're back to the napkin trying to work out the cheapest way to max. ForeverTicker recalculates the whole route from live prices, so when something gets expensive it finds the next-cheapest way around it.

**I want to use this myself, everywhere.** I'm building the tool I want for my own play: in game, in the browser, and on the go. The site already works on phones, and I'll keep making the mobile experience smoother, because some of my favorite moments to check the market are away from the game and away from home, like a few minutes of downtime at lunch to see what's moving live. A home-screen app is the next step, and maybe one day a proper Android and iPhone app. That's a stretch goal, but a fun one.

Everything here is free, with no ads, no tracking and no account, on the web at **[foreverticker.com](https://foreverticker.com)** and right in your WoW item tooltips.

### Get Started

1. **Install the addon:** download `ForeverTickerFloor-Addon.zip` from the [latest release](https://github.com/ForeverTicker/ForeverTicker/releases/latest) and unzip it into `World of Warcraft\_forever_\Interface\AddOns`. Or install it from [CurseForge](https://www.curseforge.com/wow/addons/foreverticker-floor).
2. **Get prices for your realm**, either way:
   - **Windows:** run `ForeverTickerFloor.exe` from the same release. It keeps prices fresh every 10 minutes from the tray and keeps itself and the addon up to date. The first time, Windows may say it's from an unknown publisher: *More info → Run anyway*.
   - **Mac, or no app:** download your realm's price file at [foreverticker.com](https://foreverticker.com) (*Get the Addon*) and unzip it into the same AddOns folder.
3. In game: `/reload`, then `/ft` for the ForeverTicker window. **Left Ctrl-click** any item for its 7-day price chart.

Coming from v1? Open the old app and press *Check for updates*; it moves you to v2 and keeps your realm and folder.

---

### Data Sources & The Vision for a Live Market Feed

Transparency includes being upfront about where our numbers come from today—and where we are taking them:

- **Current Baseline (Blizzard API):** Right now, ForeverTicker builds every realm's economy from scheduled pulls of the **Blizzard Auction House API**, and does all of its own math from there: no outside price feeds. Because Blizzard only publishes snapshots at fixed intervals, there is always a natural delay between dumps—especially during fast-moving raid nights or reset windows.
- **The End Goal (Opt-In Crowdsourced Live Data):** When enough players opt in to sharing anonymized Auction House scan and buy/sold trade data through the addon and companion app, ForeverTicker can bridge the gap between official API dumps and deliver a much closer-to-live market feed—still completely free, ad-free, tracker-free, and with no account registration required.

---

### The Architecture: Three Components, One Ecosystem

1. **The Market Terminal ([foreverticker.com](https://foreverticker.com))**
   A fast, dark-mode financial terminal for Azeroth. Look up price history, market depth, crafting margins, and arbitrage opportunities without account walls, banner ads, or tracking scripts.
2. **The Standalone WoW AddOn (`ForeverTicker`)**
   Injects clean, readable market data directly into your item tooltips—displaying market values, exact batch-yield craft costs, `Shift`-key reagent breakdowns, and an Auction House listing loss-guard so you never accidentally post below vendor or material cost. Works without the companion app too: download your realm's price file from the site, and your own AH scans show live prices in your tooltips.
3. **The Optional Windows Companion (`ForeverTickerFloor.exe`)**
   A lightweight system-tray utility that keeps your realm's prices fresh in `Interface\AddOns\ForeverTicker_Data` every 10 minutes, and keeps itself and the addon up to date from signed releases. If—and only if—you explicitly opt in via `/ft`, it also contributes anonymized AH scan and trade prices back to the community data pool.

**Under the hood:** a dedicated Linux server pulls every WoW: Forever auction house from Blizzard's API every 10 minutes into **PostgreSQL 18 with TimescaleDB** (a time-series extension, built for prices over time). A pricing engine works out market values, trends and every recipe's craft cost after each pull, and the site reads from it with a read-only database account. The site sits behind a Cloudflare Tunnel, so the server has no open ports for the website, and the database is backed up nightly, encrypted, off-site.

**What changed from v1:** v1 ran on my home server with a single SQLite file. v2 is a full rebuild on a dedicated server: a real time-series database, every price and craft cost recalculated from Blizzard's own data (no outside price feeds), the addon rebuilt around the `/ft` window, and the companion app rebuilt with signed self-updates.

---

### About the Builder

I've run a homelab for about ten years: building servers, writing code and making things myself, including my own DNS servers with ad and tracker blocking for my family. I've spent months at a time troubleshooting and fixing things on my own, and professionally my background is Tier 3 network troubleshooting and Linux server administration. But I'd never built anything at this scale. On WoW: Forever I'm currently leveling and gearing an Enhancement Shaman with Leatherworking and Skinning.

ForeverTicker is now about **14,500 lines of code across four languages** (Python, JavaScript, Lua and C#). For a dad of three with a full-time job, building and testing all of that by hand, to a standard fit for a public release, simply wasn't possible in the time I have. So I'll be upfront: AI did a lot of the heavy lifting, both cloud AI and AI models I host at home. Yes, the "evil AI slop" a lot of people warn about. It helped me get the math and the code right, or at least on the way to right. We'll get there. I design the features, check the math, test every build in game, run the servers, and take responsibility for every bug. More on how AI is used, and where I draw the line, is under *Radical Transparency* below.

I've also only ever built things on my own, never with a team. I'd love a few people to bounce ideas off and keep the ball rolling: developers, WoW economy nerds, or players who just want to help test. If that's you, open an issue or a discussion here on GitHub.

---

### Current Status & Public Roadmap

ForeverTicker is in **public beta**, built in the open. We believe in being upfront about what is already working, what is actively being stress-tested for bugs, and where the platform is heading next.

#### Shipped in the Beta
- **In every tooltip:** market value, 7-day average, sales per day, craft cost (typical, and right now from the cheapest listings) and disenchant value.
- **The `/ft` window:** bag value, watchlist, your professions ranked by profit with the next skill-up, items listed well under their usual price, and the week's real movers.
- **7-day price chart** for any item (Left Ctrl-click), with high/low, sales per day and a watchlist.
- **Raid Consumes:** pick a role kit, see what you already have in bags and bank, and whether to buy or craft the rest. On the site, the whole list costed off the Auction House right now.
- **Disenchant values:** what each item is worth to break down, and what in your bags to disenchant, sell or vendor.
- **Sales speed:** how many sell per day, worked out from listings disappearing between Blizzard snapshots.
- **Recipe changes from hotfixes** reach the site when they go live in game, confirmed by Blizzard's data or by players' own profession windows.
- **Loss Guard:** stops you posting below vendor price or craft cost by mistake.

#### In Active Testing (Feedback & Bug Reports Welcome)
- **Live-Priced Profession Leveling:** the cheapest route to max skill from current Auction House prices rather than a fixed guide. In game, `/ft leveling` shows the next steps from your own skill and what to buy for them; the full route, with costs and recipes you can skip, is on the site. Still hunting recipe-rank, vendor-item and skill-up bracket edge cases.
- **The Floor (opt-in sharing), live prices:** players' own full Auction House scans show prices newer than Blizzard's hourly snapshot, in a "ForeverTicker" block on the site, in tooltips and the price chart, apart from the "Blizzard API" block (Blizzard's hourly numbers) and your own last scan, each with the time it's from. Layered on top of Blizzard's data, never instead: averages, trends and craft costs stay on Blizzard's. Every scan is checked against Blizzard's data before it counts, big price moves need two players' scans to agree, and each scan is graded against Blizzard's next snapshot (the running score is public at `/api/floor/stats`).
- **Craft-vs-buy trees** for multi-step recipes, in the web terminal and the addon.

#### Planned Roadmap (Built Around What WoW Players Actually Ask For)
1. **The Floor, further:** a public accuracy page, and live prices feeding deal alerts and "right now" craft costs once the scans prove themselves.
2. **Real Sales from Shared Trades:** what actually sold and for how much, from players' own buys and sales, alongside today's estimate from disappearing listings.
3. **Personal Gold & Trade Ledger (In-Game + Web):** your own realized profit, AH cuts, deposits and margins across alts, stored locally by default.
4. **Deal Alerts:** a heads-up in game when something on your watchlist dips well under its usual price.
5. **Better Mobile, Then an App:** keep smoothing the phone experience, then make the site installable to your home screen (a web app with no app store needed), and eventually, as a stretch goal, native Android and iPhone apps.
6. **Multi-Version & Multi-Realm Expansion:** the same zero-config, ad-free terminal for other WoW versions as the pipeline matures.
7. **Stretch Goal: Dungeon & Raid Drop Rates, Our Way:** opt-in loot logging from dungeon and raid bosses, built only from WoW: Forever drops. Every rate shows how many kills it's based on and how certain it is, and ties straight into the market: what a run is likely worth in gold, at today's prices.

### Radical Transparency: How & Why This Was Built

I am building ForeverTicker as an independent hobby project with a single goal: to give everyday players and raiders a genuinely free, ad-free, all-in-one economy tool that rivals paid or ad-heavy platforms.

Because trust is earned—especially when asking players to run a Windows companion executable—here is the unfiltered truth about how this project is made:

#### 1. Full Disclosure on AI Usage (And Why I Used It)
ForeverTicker spans **roughly 14,000 lines of code across four completely different tech stacks**: a Python/FastAPI backend and economic solver on PostgreSQL + TimescaleDB, a JavaScript market-terminal frontend, a sandboxed WoW Lua addon, and a C#/.NET Windows system-tray companion app.

In real-world software engineering, a solo developer working an 8-hour day averages roughly 55–100 tested, production-ready lines of code per day once you factor in architecture, API research, debugging, and switching between four languages. Building a multi-stack platform of this size entirely by hand would take roughly **145 to 265 full 8-hour workdays (about 7 to 12 months of full-time coding)**—or well over a year working nights and weekends around a day job.

Using AI coding tools as an engineering co-pilot is what made it possible for one player to build and ship an entire end-to-end market terminal, addon, and companion ecosystem on personal time—and keep it **100% free** without subscriptions, registration walls, or ads.

There is a lot of understandable skepticism toward AI-assisted projects in the gaming community—nobody wants buggy, unmaintained "vibe-coded" abandonware or black-box executables. Here is where ForeverTicker draws the line:
- **Human Architecture & Ownership:** I design the economic models, data pipelines, and features, test every single build on my own characters in-game, maintain the server infrastructure myself, and take 100% personal responsibility for every bug and update.
- **Inspectable Client Code:** Every line of code that runs on your computer (the addon in `addon/ForeverTicker/` and the app in `app/ForeverTicker/`) is published openly in this repository.
- **Zero-Trust Binary Builds:** `ForeverTickerFloor.exe` is never compiled on my personal machine or my server. Every official release is built from scratch on GitHub's public runners directly from this repository's source code, after the full test suite passes, complete with SHA-256 checksums, a signed checksum file, and cryptographic Sigstore build provenance attestations. The website's download button and the companion's self-updater both pull from GitHub Releases, and the updater refuses any file that isn't in the signed checksum list.

#### 2. Strict Blizzard UI Add-On Policy Compliance
ForeverTicker is engineered to be 100% compliant with Blizzard's UI Add-On Development Policy:
- **Forever Free:** No paid tiers, no locked "pro" features, no ads, no registration walls, and zero in-game donation or Patreon prompts.
- **Unobfuscated Code:** Clean, human-readable Lua source.
- **Zero Memory or Input Touching:** `ForeverTickerFloor.exe` **never** reads WoW process memory, injects DLLs, hooks DirectX/graphics, or automates in-game actions. It strictly reads `SavedVariables\ForeverTicker.lua` and writes plain `.lua` files only inside `Interface\AddOns\ForeverTicker` and `Interface\AddOns\ForeverTicker_Data`.

#### 3. Zero Tracking & Opt-In Data Sharing
- **No Third-Party Analytics or Trackers:** No Google Analytics, no Meta pixels, no third-party ad networks. The server keeps no request logs and no IP addresses, raw or hashed (see [PRIVACY.md](PRIVACY.md)).
- **Off by Default, One Switch:** All community sharing (AH scans, your AH buys/sales, vendor sales, disenchant results, recipe colors, trainer and vendor lists) sits behind one switch (`shareData`), off by default. Nothing leaves your PC unless you deliberately turn it on. Every field, and why it's collected, is listed in [PRIVACY.md](PRIVACY.md) and at foreverticker.com/transparency.
- **Zero Personal Data:** BattleTags, character names, account names, guild rosters, gold balances, and local Windows folder paths are never collected or transmitted.

---

### Verify `ForeverTickerFloor.exe` Before Running

Never trust—always verify. Before running any release of `ForeverTickerFloor.exe`, you can mathematically prove that the binary matches the exact public source code in this repository:

~~powershell
# 1. Verify the SHA-256 checksum against SHA256SUMS.txt on the Releases page
Get-FileHash .\ForeverTickerFloor.exe -Algorithm SHA256

# 2. Verify the cryptographic GitHub Build Provenance Attestation (requires GitHub CLI)
gh attestation verify .\ForeverTickerFloor.exe -R ForeverTicker/ForeverTicker
~~

---

### Licensing & Project Governance

ForeverTicker is governed under the **[PolyForm Noncommercial License 1.0.0](LICENSE)**.
- **For Players:** Free to download, inspect, and use for personal gameplay forever.
- **For Commercial Entities:** You may not repackage, host, sell, or monetize ForeverTicker (including ad-supported clones or paid bundles). All core development and economic modeling are maintained in-house to keep the platform fast, cohesive, and free from commercial bloat.

See [PRIVACY.md](PRIVACY.md) and [SECURITY.md](SECURITY.md) for full technical details on network boundaries, data handling, and vulnerability reporting.
