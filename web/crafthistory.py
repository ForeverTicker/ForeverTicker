"""Craft cost over time, for the item chart.

The engine (server/engine.py) decides HOW a recipe is made today: which
materials are bought on the AH, bought from a vendor, crafted from other
materials, or farmed (calc.craft.mats). This module only re-prices those same
choices at past moments, so the chart shows what the recipe would have cost to
make at each hour's (or day's) prices:

  * AH material      -> its price at that time (the cheap end, p5, as the chart's
                        own line); carried forward from its last known price
  * vendor material  -> the vendor price (fixed)
  * crafted material -> broken down into what IT is made from, same rules
  * farmed material  -> not included (soulbound; the player farms it)

A point is left out while any AH material has no price yet, never guessed.
Pure functions, no database.
"""
from bisect import bisect_right

MAX_DEPTH = 4


def flatten(mats: list[dict], avg_yield: float, makers: dict, depth: int = 0):
    """Materials for ONE item made by a recipe -> ({AH item: qty}, fixed copper),
    or None when a crafted material has no known recipe.
    mats: [{item_id, qty, how, unit_c}]; makers: {item_id: (mats, avg_yield)}."""
    y = float(avg_yield or 1) or 1.0
    ah, fixed = {}, 0.0
    for m in mats:
        q = m["qty"] / y
        how = m["how"]
        if how == "buy":
            ah[m["item_id"]] = ah.get(m["item_id"], 0.0) + q
        elif how == "vendor":
            fixed += q * (m["unit_c"] or 0)
        elif how == "craft":
            maker = makers.get(m["item_id"])
            if maker is None or depth >= MAX_DEPTH:
                return None
            sub = flatten(maker[0], maker[1], makers, depth + 1)
            if sub is None:
                return None
            for i, sq in sub[0].items():
                ah[i] = ah.get(i, 0.0) + q * sq
            fixed += q * sub[1]
        elif how == "farm":
            continue
        else:
            return None
    return ah, fixed


def series(ah: dict, fixed: float, prices: dict, times: list) -> list:
    """Cost per item at each time in `times`.
    prices: {item: [(time, copper), ...] sorted by time}. Returns [(time, copper or None)]."""
    out = []
    for t in times:
        total, ok = fixed, True
        for item, q in ah.items():
            pts = prices.get(item) or []
            k = bisect_right(pts, (t, float("inf"))) - 1
            if k < 0:
                ok = False
                break
            total += q * pts[k][1]
        out.append((t, int(round(total)) if ok else None))
    return out
