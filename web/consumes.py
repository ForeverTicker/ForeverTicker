"""Raid consumables calculator: what a shopping list costs bought off the AH right
now, against crafting it yourself with every material bought right now.

Buying right now walks up the actual listings (market.depth_latest, cheapest
first), so 20 flasks cost what the 20 cheapest flasks cost, not 20 x the
cheapest one. When fewer are listed than you need, the shortfall is reported and
left unpriced: never guessed.

Crafting uses the recipe the engine prices for the item (calc.craft: which
materials are bought, bought from a vendor, crafted, or farmed). Crafted parts
are broken down into their own materials. Material needs from every line are
added up first and bought together, so two recipes needing Black Lotus buy
from one walk up the Black Lotus listings. Vendor goods cost the vendor price;
soulbound materials are listed to farm, not priced. Pure functions, no database.
"""
import math

MAX_DEPTH = 4


def walk(prices, qtys, n: int) -> dict:
    """Buy n units from listings sorted cheapest first.
    -> {cost, filled, short, top_unit} (cost covers the filled units only)."""
    cost, filled, top = 0, 0, None
    for p, q in zip(prices or [], qtys or []):
        if filled >= n:
            break
        take = min(q, n - filled)
        cost += p * take
        filled += take
        top = p
    return {"cost": int(cost), "filled": filled, "short": max(0, n - filled), "top_unit": top}


def materials(mats: list[dict], makers: dict, per: float = 1.0, depth: int = 0):
    """Materials for `per` crafts of a recipe -> (ah {item: qty}, vendor {item: (qty, unit)},
    farm {item: qty}), or None when a crafted part has no known recipe.
    makers: {item: (mats, avg_yield)} for crafted parts."""
    ah, vendor, farm = {}, {}, {}
    for m in mats:
        q = m["qty"] * per
        iid, how = m["item_id"], m["how"]
        if how == "buy":
            ah[iid] = ah.get(iid, 0.0) + q
        elif how == "vendor":
            vendor[iid] = (vendor.get(iid, (0.0, m["unit_c"] or 0))[0] + q, m["unit_c"] or 0)
        elif how == "farm":
            farm[iid] = farm.get(iid, 0.0) + q
        elif how == "craft":
            maker = makers.get(iid)
            if maker is None or depth >= MAX_DEPTH:
                return None
            sub = materials(maker[0], makers, q / (float(maker[1] or 1) or 1.0), depth + 1)
            if sub is None:
                return None
            for k, v in sub[0].items():
                ah[k] = ah.get(k, 0.0) + v
            for k, (v, u) in sub[1].items():
                vendor[k] = (vendor.get(k, (0.0, u))[0] + v, u)
            for k, v in sub[2].items():
                farm[k] = farm.get(k, 0.0) + v
        else:
            return None
    return ah, vendor, farm


def _buy_bill(line_mats: dict, ids, depth: dict):
    """Add up the materials of the given lines and buy them together.
    -> (bought {item: walk+need}, vendor {item: (qty, unit)}, farm {item: qty})."""
    need_ah, need_vendor, need_farm = {}, {}, {}
    for iid in ids:
        ah, vendor, farm = line_mats[iid]
        for k, v in ah.items():
            need_ah[k] = need_ah.get(k, 0.0) + v
        for k, (v, u) in vendor.items():
            need_vendor[k] = (need_vendor.get(k, (0.0, u))[0] + v, u)
        for k, v in farm.items():
            need_farm[k] = need_farm.get(k, 0.0) + v
    bought = {}
    for k, v in need_ah.items():
        n = math.ceil(v - 1e-9)
        bought[k] = dict(walk(*(depth.get(k) or ([], [])), n), need=n)
    return bought, need_vendor, need_farm


def _mats_out(bought, need_vendor, need_farm) -> list[dict]:
    return ([{"item_id": k, "how": "buy", **b} for k, b in bought.items()] +
            [{"item_id": k, "how": "vendor", "need": math.ceil(v - 1e-9), "cost": int(round(math.ceil(v - 1e-9) * u)),
              "unit": u} for k, (v, u) in need_vendor.items()] +
            [{"item_id": k, "how": "farm", "need": math.ceil(v - 1e-9)} for k, v in need_farm.items()])


def _bill_total(mats_out) -> int:
    return sum(m["cost"] for m in mats_out if m["how"] in ("buy", "vendor"))


def plan(lines: list[tuple[int, int]], recipes: dict, makers: dict, depth: dict,
         picks: dict | None = None) -> dict:
    """lines: [(item, qty)]; recipes: {item: (mats, avg_yield)} for items that can be
    crafted; depth: {item: (prices, qtys)}; picks: {item: "ah"|"craft"}, the player's
    own choice per line (default: the cheaper way).
    -> per-line AH and craft costs, totals, and the material list for the lines the
    player is crafting (bought together)."""
    picks = picks or {}
    out_lines, line_mats = [], {}
    for iid, qty in lines:
        ah_buy = walk(*(depth.get(iid) or ([], [])), qty)
        line = {"item_id": iid, "qty": qty, "ah": ah_buy, "craftable": False, "crafts": None}
        rec = recipes.get(iid)
        if rec:
            crafts = math.ceil(qty / (float(rec[1] or 1) or 1.0))
            mats_ = materials(rec[0], makers, crafts)
            if mats_ is not None:
                line.update(craftable=True, crafts=crafts)
                line_mats[iid] = mats_
        out_lines.append(line)

    # "Craft it all": every craftable line's materials bought once, together
    bought, need_vendor, need_farm = _buy_bill(line_mats, list(line_mats), depth)
    avg_unit = {k: (b["cost"] / b["filled"] if b["filled"] else None) for k, b in bought.items()}

    # each line's share of the material bill, at the combined average price
    for line in out_lines:
        if not line["craftable"]:
            line["craft"] = None
            continue
        ah, vendor, farm = line_mats[line["item_id"]]
        short = [k for k in ah if avg_unit.get(k) is None or bought[k]["short"]]
        cost = sum(v * (avg_unit.get(k) or 0) for k, v in ah.items()) + sum(v * u for v, u in vendor.values())
        line["craft"] = {"cost": int(round(cost)), "complete": not short, "short_mats": short,
                         "farm": {k: math.ceil(v - 1e-9) for k, v in farm.items()}}
    all_mats = _mats_out(bought, need_vendor, need_farm)

    ah_total = sum(l["ah"]["cost"] for l in out_lines)
    ah_complete = all(l["ah"]["short"] == 0 for l in out_lines)
    craft_lines = [l for l in out_lines if l["craftable"]]
    craft_total = _bill_total(all_mats)
    craft_complete = all(b["short"] == 0 for b in bought.values())
    # cheapest way per line: craft only when it's possible, fully priced, and cheaper
    best_total, best_complete = 0, True
    for l in out_lines:
        c = l["craft"]
        use_craft = bool(c and c["complete"] and (l["ah"]["short"] or c["cost"] < l["ah"]["cost"]))
        l["cheaper"] = "craft" if use_craft else "ah"
        best_total += c["cost"] if use_craft else l["ah"]["cost"]
        best_complete &= (c["complete"] if use_craft else l["ah"]["short"] == 0)
        # the player's pick; crafting is only possible when there is a recipe
        p = picks.get(l["item_id"])
        l["chosen"] = p if p in ("ah", "craft") and (p == "ah" or l["craftable"]) else l["cheaper"]
        l["picked"] = l["item_id"] in picks

    # "Your total": what you buy at AH prices + one material bill for what you craft
    mine_craft = [l["item_id"] for l in out_lines if l["chosen"] == "craft"]
    m_bought, m_vendor, m_farm = _buy_bill(line_mats, mine_craft, depth)
    mine_mats = _mats_out(m_bought, m_vendor, m_farm)
    mine_buy = [l for l in out_lines if l["chosen"] == "ah"]
    mine_total = sum(l["ah"]["cost"] for l in mine_buy) + _bill_total(mine_mats)
    mine_complete = all(l["ah"]["short"] == 0 for l in mine_buy) and all(b["short"] == 0 for b in m_bought.values())
    return {"lines": out_lines, "materials": mine_mats,
            "totals": {"ah": ah_total, "ah_complete": ah_complete,
                       "craft": craft_total, "craft_complete": craft_complete,
                       "craft_covers_all": len(craft_lines) == len(out_lines),
                       "best": best_total, "best_complete": best_complete,
                       "mine": mine_total, "mine_complete": mine_complete,
                       "mine_crafting": len(mine_craft), "mine_buying": len(mine_buy)}}


def now_cost(mats: list[dict], avg_yield: float, makers: dict, depth: dict) -> dict:
    """One craft of a recipe with every material bought right now, for the item page.

    Each reagent costs the cheapest of what's possible right now: buying it off the
    current listings (walking up them for the quantity needed), the vendor price, or,
    for parts the engine crafts, crafting them from their own materials bought right now.
    A material that isn't listed in the quantity needed (and can't be made instead) makes
    the total incomplete: the cost then covers only what is listed, and is flagged.
    -> {cost, per_item, complete, reagents: [{item_id, qty, how, cost, unit, short}]}"""
    def part(iid, how, unit_c, need, depth_left):
        """(cost, how, short) for `need` units of one material."""
        options = []
        if how == "vendor":
            return need * (unit_c or 0), "vendor", 0
        if how == "farm":
            return 0, "farm", 0
        w = walk(*(depth.get(iid) or ([], [])), need)
        if w["filled"]:
            options.append((w["cost"], "buy", w["short"]))
        maker = makers.get(iid) if how == "craft" else None
        if maker is not None and depth_left > 0:
            crafts = math.ceil(need / (float(maker[1] or 1) or 1.0) - 1e-9)
            sub = [part(m["item_id"], m["how"], m["unit_c"], m["qty"] * crafts, depth_left - 1) for m in maker[0]]
            options.append((sum(s[0] for s in sub), "craft", sum(s[2] for s in sub)))
        if not options:
            return 0, "buy", need
        # fully available first, then cheapest
        return min(options, key=lambda o: (o[2] > 0, o[0]))

    out, total, complete = [], 0, True
    for m in mats:
        cost, how, short = part(m["item_id"], m["how"], m["unit_c"], m["qty"], MAX_DEPTH)
        out.append({"item_id": m["item_id"], "qty": m["qty"], "how": how, "cost": int(round(cost)),
                    "unit": int(round(cost / m["qty"])) if m["qty"] and how != "farm" and not short else None,
                    "short": short})
        total += int(round(cost))
        complete &= short == 0
    if not any(r["how"] != "farm" for r in out):
        complete = False                 # nothing to buy: no right-now price to give
    y = float(avg_yield or 1) or 1.0
    return {"cost": total, "per_item": int(round(total / y)), "complete": complete, "reagents": out}
