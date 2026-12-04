<p align="center">
  <img src="docs/screenshots/banner.png" alt="ForeverTicker Market Terminal" width="100%" />
</p>

# ForeverTicker

**Live Auction House Market Terminal & Crafting Profit Engine for World of Warcraft: Forever**  
🌐 **Live App:** [foreverticker.com](https://foreverticker.com) • 🐛 **Feedback & Bug Reports:** [Open an Issue](https://github.com/ForeverTicker/ForeverTicker/issues/new/choose)

---

### What Is ForeverTicker?

ForeverTicker brings a clean, stock-terminal workflow to the **World of Warcraft: Forever** Auction House. Instead of guessing whether a stack of herbs is overpriced or manually calculating reagent costs in a spreadsheet before crafting, ForeverTicker tracks hourly auction snapshots across US realms and pairs live market depth with a curated 288-recipe crafting profit engine.

It is currently in **Public Beta**—hourly price history builds automatically over time as the collector banks new snapshots.

---

### Preview

<p align="center">
  <img src="docs/screenshots/Pic1.png" alt="ForeverTicker Live Market Terminal" width="100%" />
  <br><em>Live AH Market Terminal with 5th-percentile clean pricing, overlays, and supply signals</em>
</p>

| Crafting Profit Engine | Enchanting Mat Cost |
| :---: | :---: |
| <img src="docs/screenshots/crafting-profits.png" alt="Crafting Profit Engine" width="100%" /> | <img src="docs/screenshots/enchant-costs.png" alt="ForeverTicker View" width="100%" /> |

---

### Key Features

* **Mobile & On-the-Go Access (No Login Required)**
  - Responsive layout tuned for both desktop and mobile browsers so you can check Auction House prices, craft margins, and watchlists from your phone between runs or away from your PC.
  - Near-real-time **hourly AH snapshots** keep market data fresh without needing an account, login, or addon sync.
* **Multi-Realm & Faction Support**
  * Instant switching between **US PvP** and **US PvE** (Horde & Alliance) auction houses (`110`, `111`, `113`, `114`).
  * Fast autocomplete search across **6,200+ items** with live prices shown right in the search dropdown.
* **Stock-Style Market Terminal & Price Charting**
  * **Timeframes & Moving Average:** Toggle between `1D`, `7D`, `14D`, and `30D` views on a clean interactive price chart alongside a live **7-Day Average** benchmark.
  * **5th-Percentile Clean Pricing:** Filters out the cheapest 5% of listed units by default so 1-copper bait listings and misclicks don't skew the real market price—with a one-click toggle to view **Raw Min Buyout** when sniping.
  * **Market Depth & Buy/Sell Signals:** Tracks active AH supply, 24-hour and 14-day price ranges, supply tightening/building deltas, and automated market signals (**Breakout / Peak**, **Fair Value**, or **Dip / Buy Zone** vs. the 7-day average).
  * **Flexible Display:** Switch between classic WoW currency (`15g 64s`) and decimal gold (`15.64g`), plus Dark and Light themes.
  * **Item Hover Tooltips:** Hovering over any item icon displays official Blizzard item metadata (quality, class/subclass), clean vs. raw prices, active supply, 7D average, and Master Sheet recipe usage.
* **Live Crafting Profit Engine & Enchant Costs**
  * **288 Curated Recipes (Skill 125–300):** Covers all 8 professions (*Alchemy, Tailoring, Leatherworking, Blacksmithing, Engineering, Enchanting, Cooking,* and *First Aid*) synced from the Master Sheet, with fixed NPC vendor prices factored in automatically.
  * **True Net Margins:** Every craft calculation automatically deducts the **5% Auction House cut** and flags items as **PROFIT** (`+1g` or more), **TIGHT** (`< +1g`), or **LOSS**.
  * **Dynamic Reagent & Recipe Drill-Down:** Viewing a raw material shows every profitable craft that uses it; viewing a crafted item breaks down its exact reagent shopping list (AH vs. Vendor).
  * **Dedicated Enchant Costs Tab:** Quick lookup for live enchanting material costs across realms.

---

### Under the Hood

ForeverTicker is self-hosted bare-metal on Ubuntu using a lightweight, zero-bloat stack:

* **Backend:** Python 3.12 + **FastAPI** & **Uvicorn**
* **Database:** **SQLite** storing hourly price ticks, cached Blizzard item metadata/icons, vendor prices, and synced recipes
* **Data Pipeline:** Automated `systemd` hourly collector pulling official Blizzard `dynamic-forever-us` auction snapshots (`:05` past every hour), paired with TradeSkillMaster (TSM) regional pricing and sale-rate data
* **Frontend:** Vanilla HTML/CSS/JS with **TradingView Lightweight Charts**

---

### Beta Roadmap & Known Notes

* **Twink BiS Cost Builder (19 / 29 / 39 / 49):** Know the approximate gold cost of a twink **before you even start leveling**. Reference known BiS gear for each bracket (AH BoEs, crafted pieces, and full enchant mat costs) using live realm/faction market data—and **compare classes side-by-side in the same bracket** to see if the current market sways your pick.
* **Historical Depth:** Multi-day views (`7D / 14D / 30D`) and the 7-day moving average become richer as consecutive days of hourly snapshots accumulate.
* **Mobile Polish & On-the-Go Navigation:** Tighten mobile layouts, touch targets, and quick-switching controls while keeping charts, filters, and search results uncluttered so checking prices, watchlists, and craft margins on a phone works smoothly between runs or away from your PC—with no login required.
* **Cross-Faction Chart Overlay & "Shuffle" Flip Finder:** Add cross-faction price data as an optional chart overlay and factor in neutral Auction House cuts (15% neutral AH fee vs. 5% faction AH fee) on cross-faction quick flips, flagging opportunities as a **Shuffle** whenever net profit stays positive after fees.
* **TradeSkillMaster (TSM) Import & Price String Helpers:** Export watchlists or profitable craft/shuffle item lists as ready-to-paste TSM group import strings (`i:itemID`) and provide optional TSM custom price string templates aligned with clean pricing, craft margins, and AH cut logic.
* **Market-Driven Profession Leveling Calculator (Any Start → Target Range):** Pick any current and target skill level (e.g., `1 → 300`, `1 → 225`, or `240 → 300`) and automatically calculate the cheapest step-by-step path using live AH data—factoring in **recipe/pattern and trainer costs**, expected skill-up probabilities, reagent costs, and optional resale recovery so you know the exact upfront gold cost before committing or dropping a maxed profession.
* **Discord Companion Bot (Theoretical Idea):** Explore a lightweight query bot backed by the backend API where commands like `/price runecloth` return full market metrics right inside a self-contained Discord card—with an optional **Full Market View** link to `foreverticker.com` rather than forcing players to leave Discord.
* **In-Game Addon Support (Stretch Goal):** Bring market pricing, craft/enchant margins, and profession leveling steps directly into the game with a clean UI (and possibly lightweight price charts)—still a long-term goal since this would be my first WoW addon.
---

### Why I Built ForeverTicker

I'm a father of two (soon to be three!) who loves the WoW Classic experience. I fell out of love with retail after Battle for Azeroth, never liked private servers, and wished Classic would come back. When it did, I raided at a high level with some great people—I was just broke along the way.

ForeverTicker started as a personal spreadsheet about a week ago and grew into a project with one simple goal: giving the WoW: Forever community a fast, genuinely useful market tool without ads, tracking, forced logins, or credit card info being sent to who knows where. I'm not trying to quit my day job—I just love this game and want to build something that makes life easier for players.

---

### Found a Bug or Have an Idea?

Testers are welcome to submit bug reports, missing recipes, or feature suggestions anytime on the **[GitHub Issues](https://github.com/ForeverTicker/ForeverTicker/issues/new/choose)** page—just include the **Realm/Faction** and **Item Name** if you're reporting a price or icon issue.


---

### Legal & Attribution

* **Blizzard Entertainment:** World of Warcraft, Warcraft, and Blizzard Entertainment are trademarks or registered trademarks of Blizzard Entertainment, Inc. in the U.S. and/or other countries. ForeverTicker is an unofficial fan-made project and is not affiliated with, endorsed, or sponsored by Blizzard Entertainment.
* **TradeSkillMaster (TSM):** ForeverTicker is not affiliated with or endorsed by TradeSkillMaster (TSM). Live auction house data is sourced from the Blizzard Battle.net API, and regional pricing estimates incorporate public data from TradeSkillMaster (TSM).
* **Charting:** Powered by TradingView Lightweight Charts (Apache License 2.0).
* **Privacy & Terms:** See [Legal, Privacy & Terms](https://foreverticker.com/static/legal.html).

---

## Transparency, AI Usage & Build Verification

### Why This Exists
ForeverTicker is a free, ad-free, tracker-free hobby project built to give everyday World of Warcraft players and raiders fast access to real market and crafting data without paywalls, bloat, or tracking scripts.

### How It Was Built & Project Governance
AI coding tools are used extensively to help write, refactor, and debug parts of the Python backend, Lua addon, and C# companion app. Every feature is designed, tested in-game, and maintained in-house by the project owner. All client-side code (`addon/Core.lua` and `addon/ForeverTickerApp.cs`) is published openly so anyone can inspect what runs on their PC.

### License & Anti-Commercial Policy
ForeverTicker is licensed under the **PolyForm Noncommercial License 1.0.0** (see [LICENSE](LICENSE)). You are free to inspect the source and use the official tools for personal gameplay, but commercial use, paid forks, ad-supported clones, and use of the ForeverTicker name or branding on derivative projects are prohibited.

### Blizzard Policy Compliance
- 100% free with no paid tiers, locked features, ads, or in-game donation prompts.
- Unobfuscated, readable Lua source code.
- The optional companion app **never** reads WoW process memory, injects DLLs, hooks graphics, or automates inputs. It only reads/writes plain `.lua` files inside `SavedVariables` and `Interface\AddOns\ForeverTicker`.

### Verifying `ForeverTicker.exe`
~~powershell
# 1. Compare SHA-256 against SHA256SUMS.txt on the Releases page
Get-FileHash .\ForeverTicker.exe -Algorithm SHA256

# 2. Verify GitHub Build Provenance Attestation (requires GitHub CLI)
gh attestation verify .\ForeverTicker.exe -R ForeverTicker/ForeverTicker
~~

See [PRIVACY.md](PRIVACY.md) and [SECURITY.md](SECURITY.md) for full data and security details.
