"""Items a trade-goods vendor stocks in unlimited quantity.

Blizzard publishes a `purchase_price` for every item but never says which items a
vendor actually *sells*, so the list of names lives here and the price comes from
Blizzard (see `sync_forever_catalog.sync_vendor_prices`). Nothing in this file is
a price.

Why it matters: these items never drop and never gather. A tailor levelling 1-300
needs hundreds of thread and dye, and every one of them is a few copper at any
trade-goods stall. Pricing them off the auction house instead put Tailoring
1-300 at 721g, most of it thread, and it also produced nonsense warnings about
thin auction-house supply on an item with infinite vendor stock.

**Unlimited is the point.** A vendor item with limited stock still has to compete
with the auction house, because you can clear the vendor out. An unlimited one
cannot run out, so its vendor price is a hard ceiling on what the material costs
and `pricing.reagent_unit` uses it directly. Only add a name here when the stock
is genuinely infinite.

Sources: each name below is listed as unlimited stock on the Classic-era
trade-goods vendor pages at warcraft.wiki.gg and in the wowclassicdb vendor
inventories (which mark stock explicitly). WoW Forever keeps these vendors, and
players confirm them for real as they open vendor windows with sharing on
(`forever_vendor_items`, which wins over this list wherever it has a row).

Deliberately absent, pending confirmation from a Forever player rather than a
guess from Classic: Green Dye, Orange Dye and Pink Dye (tailoring-supply dyes
whose stock we have not verified); Ice Cold Milk and Refreshing Spring Water
(innkeeper staples used by Cooking); Imbued Vial; and every Forever-only
material, such as Magenta Dye, Cerulean Dye, Viridian Dye, Holy Salts and
Exquisite Spices, which have no Classic vendor page at all. `forever_obs`
picks those up automatically once someone opens the right vendor window.
"""

# Keyed by lowercase name: `vendor_prices` is a name list, and item IDs for these
# staples differ between the Classic and Forever catalogs often enough that the
# name is the more durable key. Resolution to an item_id happens in pricing.py.
UNLIMITED_VENDOR_STAPLES: frozenset[str] = frozenset({
    # Thread — Tailoring and Leatherworking, every tier
    "coarse thread",
    "fine thread",
    "silken thread",
    "heavy silken thread",
    "rune thread",
    # Dye and bleach — Tailoring
    "bleach",
    "black dye",
    "blue dye",
    "gray dye",
    "purple dye",
    "red dye",
    "yellow dye",
    # Vials — Alchemy
    "empty vial",
    "leaded vial",
    "crystal vial",
    # Flux and coal — Blacksmithing
    "weak flux",
    "strong flux",
    "coal",
    # Stocks — Engineering and Blacksmithing
    "wooden stock",
    "heavy stock",
    # Salt and spices — Cooking, and Salt for Leatherworking
    "salt",
    "mild spices",
    "hot spices",
    "soothing spices",
})


def is_staple(name: str | None) -> bool:
    """True if a vendor stocks this item without limit."""
    return (name or "").strip().lower() in UNLIMITED_VENDOR_STAPLES
