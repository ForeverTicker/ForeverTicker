# Next release: 2.3.0-beta.11

Changes on `main` since beta.10, collected here for the release description. Clear this list after publishing.

- **New: craft cost on every tooltip, at right-now prices.** Craftable items always show a Craft block (no Shift needed, so it works when you click an item linked in trade chat): what crafting one costs with the newest price for each material (your scan, players' shared scans or Blizzard's), and how much less or more that is than buying it. Vendor goods stay at vendor price, and parts you'd craft are priced as crafts.
- The Home page now says, up front, that **Left Ctrl + click** (or your key from Settings) on any item anywhere opens its 7-day price chart.
- **Fixed: the Crafting page showed only a few of your recipes.** The game's profession window numbers recipes differently from Blizzard's web data, so most recipes you know weren't matched to their prices (a 300 Leatherworker saw 3). They're now matched by the item they make (or by name, for enchants). Open each profession window once after updating to refresh the list. This also fixes the bar's "next skill-up" for the same recipes.
- The Crafting page now says what it shows (each recipe's cost to make and sale price on your realm, most profitable first), and hovering a column name explains it.
- **New: search from anywhere.** A search box in the middle of the ForeverTicker window's top bar ("Search item price"): start typing on any page and it opens Prices with the results. The search on the Prices page still works too.
- Fixed: text on the Home page's top tiles (Realm prices) could spill out of its box. Each tile now keeps to two lines; hover a tile for the full explanation.
- The top bar's "Reload for newer prices" button is now just "Reload" (hover it for what it does), to make room for the search.
