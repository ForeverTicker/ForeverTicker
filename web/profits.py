"""Top crafts to sell, per profession.

A craft makes the list when, at current market data:
  * Sell price = what you'd list at now: the lower of the item's market value
    and today's cheap end of the AH (p5 of the latest snapshot), so the list
    never assumes you can sell above what others are asking right now.
  * Profit if it sells on the first post = sell price x (1 - 5% AH cut) - craft
    cost per item. It must be at least 50s.
  * Profit if it takes a second post = the same minus one lost 24h deposit. It
    must still be above zero.
  * The item sells on most posts: at least 55% of near-market listings sold in
    the last 7 days (at least 10 finished), so about 80% sell within two posts.
  * The price is trustworthy (confidence >= 0.5, not flagged far above the
    region) and the item can be sold (not bind on pickup).
  * Soulbound materials (Demonic Rune...) can't be bought; the player farms
    them, so the cost covers only what is bought and the row is tagged "+ Farm".
Crafts that pass on profit but whose sell rate hasn't been measured yet are
listed separately as "not ranked yet", never mixed into the ranking.
"""
import math

AH_CUT = 0.05
MIN_PROFIT_C = 5000             # 50s on the first post
MIN_SELL_RATE = 0.55            # per post; 1 - 0.45^2 = ~80% within two posts
MIN_CONFIDENCE = 0.5
TOP_N = 20


def sell_price(market_c, latest_c, listed_qty):
    """List at the lower of the market value and today's cheap end."""
    if not market_c:
        return None
    if latest_c and listed_qty and latest_c < market_c:
        return int(latest_c)
    return int(market_c)


def within_two_posts(rate):
    return None if rate is None else 1 - (1 - rate) ** 2


def evaluate(c: dict) -> dict | None:
    """One craft -> its numbers, or None if it can't be judged or sold at all."""
    if not c.get("item_id") or c.get("bop") or c.get("far_above_region"):
        return None
    if (c.get("confidence") or 0) < MIN_CONFIDENCE:
        return None
    sell = sell_price(c.get("market_c"), c.get("latest_c"), c.get("listed_qty"))
    if not sell:
        return None
    y = float(c.get("yield") or 1)
    unit_cost = c["cost_c"] / y
    first = math.floor(sell * (1 - AH_CUT)) - unit_cost
    deposit = c.get("deposit_c") or 0
    second = first - deposit
    rate = c.get("sell_rate")
    now = c.get("now_cost_c")
    now_first = math.floor(sell * (1 - AH_CUT)) - now if now is not None and c.get("now_complete") else None
    return {**c, "sell_c": sell, "unit_cost_c": int(round(unit_cost)), "profit_first_c": int(math.floor(first)),
            "now_profit_first_c": now_first,
            "profit_second_c": int(math.floor(second)), "deposit_c": deposit,
            "within_two_posts": within_two_posts(rate)}


def rank(crafts: list[dict], top_n: int = TOP_N) -> dict:
    """crafts: rows with profession, recipe_id, name, item_id, cost_c, yield,
    market_c, latest_c, listed_qty, confidence, far_above_region, bop,
    deposit_c (per item, 24h), sell_rate, sold_per_day.
    Returns {profession: {"ranked": [...], "unmeasured": [...], "slow": n}}."""
    out = {}
    best = {}
    for c in crafts:
        e = evaluate(c)
        if e is None or e["profit_first_c"] < MIN_PROFIT_C or e["profit_second_c"] <= 0:
            continue
        # one row per item and profession: the cheapest recipe that makes it
        k = (e["profession"], e["item_id"])
        if k not in best or e["unit_cost_c"] < best[k]["unit_cost_c"]:
            best[k] = e
    for (prof, _), e in best.items():
        p = out.setdefault(prof, {"ranked": [], "unmeasured": [], "slow": 0})
        if e["sell_rate"] is None:
            p["unmeasured"].append(e)
        elif e["sell_rate"] >= MIN_SELL_RATE:
            p["ranked"].append(e)
        else:
            p["slow"] += 1
    for p in out.values():
        p["ranked"].sort(key=lambda e: (-e["profit_first_c"], e["name"]))
        p["unmeasured"].sort(key=lambda e: (-e["profit_first_c"], e["name"]))
        p["ranked"] = p["ranked"][:top_n]
        p["unmeasured"] = p["unmeasured"][:top_n]
    return out
