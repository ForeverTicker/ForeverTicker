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


def plan(lines: list[tuple[int, int]], recipes: dict, makers: dict, depth: dict) -> dict:
    """lines: [(item, qty)]; recipes: {item: (mats, avg_yield)} for items that can be
    crafted; depth: {item: (prices, qtys)}.
    -> per-line AH and craft costs, the combined material list, and totals."""
    out_lines, need_ah, need_vendor, need_farm, line_mats = [], {}, {}, {}, {}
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
                for k, v in mats_[0].items():
                    need_ah[k] = need_ah.get(k, 0.0) + v
                for k, (v, u) in mats_[1].items():
                    need_vendor[k] = (need_vendor.get(k, (0.0, u))[0] + v, u)
                for k, v in mats_[2].items():
                    need_farm[k] = need_farm.get(k, 0.0) + v
        out_lines.append(line)

    # buy every AH material once, for the whole list
    bought = {}
    for k, v in need_ah.items():
        n = math.ceil(v - 1e-9)
        bought[k] = dict(walk(*(depth.get(k) or ([], [])), n), need=n)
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

    mats_out = ([{"item_id": k, "how": "buy", **b} for k, b in bought.items()] +
                [{"item_id": k, "how": "vendor", "need": math.ceil(v - 1e-9), "cost": int(round(math.ceil(v - 1e-9) * u)),
                  "unit": u} for k, (v, u) in need_vendor.items()] +
                [{"item_id": k, "how": "farm", "need": math.ceil(v - 1e-9)} for k, v in need_farm.items()])

    ah_total = sum(l["ah"]["cost"] for l in out_lines)
    ah_complete = all(l["ah"]["short"] == 0 for l in out_lines)
    craft_lines = [l for l in out_lines if l["craftable"]]
    craft_total = sum(b["cost"] for b in bought.values()) + sum(m["cost"] for m in mats_out if m["how"] == "vendor")
    craft_complete = all(b["short"] == 0 for b in bought.values())
    # cheapest way per line: craft only when it's possible, fully priced, and cheaper
    best_total, best_complete = 0, True
    for l in out_lines:
        c = l["craft"]
        use_craft = bool(c and c["complete"] and (l["ah"]["short"] or c["cost"] < l["ah"]["cost"]))
        l["cheaper"] = "craft" if use_craft else "ah"
        best_total += c["cost"] if use_craft else l["ah"]["cost"]
        best_complete &= (c["complete"] if use_craft else l["ah"]["short"] == 0)
    return {"lines": out_lines, "materials": mats_out,
            "totals": {"ah": ah_total, "ah_complete": ah_complete,
                       "craft": craft_total, "craft_complete": craft_complete,
                       "craft_covers_all": len(craft_lines) == len(out_lines),
                       "best": best_total, "best_complete": best_complete}}
