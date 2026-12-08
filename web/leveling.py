"""Profession leveling routes (1 to 300) from v2 data.

Same method as v1, on WoW: Forever data:
  * skill-up chance: orange (below yellow) 100%; from yellow to gray
    (gray - skill) / (gray - yellow), the long-standing WoW formula,
  * expected crafts per point = 1 / chance, plus a bad-luck buffer (default
    15%) on anything that is not orange,
  * at every skill point the cheapest expected cost wins; a pattern bought on
    the AH is spread over the points the recipe can still cover and charged once,
  * to keep the number of recipes to learn down, the route stays on its current
    recipe unless another is over 10% cheaper for the point (and 50c+),
  * consecutive points on one recipe become a bracket; materials add up into a
    shopping list with a max-buy price (baseline x (1 + overpay tolerance)).
Craft costs come from the engine (calc.craft), never recalculated here.

Modes:
  flat     cost only
  recover  cost minus what the crafted items return when sold to a vendor.
           Only vendor sell-back is counted: AH resale needs sales-per-day
           data, which arrives with the v2 addon.
Left out, and said so in the warnings: cooldown recipes, recipes with no
client skill data, recipes whose pattern exists but is not on this AH
(a drop you would have to find), recipes not known to be in WoW: Forever.
"""
from __future__ import annotations

import math
import time

PATTERN_PREFIX = {
    "Alchemy": "Recipe: ", "Blacksmithing": "Plans: ", "Cooking": "Recipe: ", "Enchanting": "Formula: ",
    "Engineering": "Schematic: ", "First Aid": "Manual: ", "Leatherworking": "Pattern: ", "Tailoring": "Pattern: ",
}


SWITCH_MARGIN = 1.10     # switch recipe only when it is over 10% cheaper per point...
SWITCH_MIN_C = 50        # ...and saves at least 50 copper for that point


def skill_up_chance(skill: int, learn: int, yellow: int, gray: int) -> float:
    if skill < learn or skill >= gray:
        return 0.0
    if skill < yellow:
        return 1.0
    return (gray - skill) / float(gray - yellow)


def pattern_source(learned_from: str, pat, base: dict):
    """How a recipe is learned, and what it costs. None = not obtainable here
    (a drop or quest pattern that isn't on this auction house).
    pat = (item_id, name, market_c on this AH, vendor price from Blizzard) or None."""
    on_ah = bool(pat and pat[2])
    if learned_from == "trainer":
        return {"source": "Trainer", "item_id": None, "name": None, "live_c": 0, "base_c": 0}
    if learned_from == "vendor":
        vendor_c = pat[3] if pat else None
        if on_ah and (not vendor_c or pat[2] < vendor_c):
            return {"source": "AH", "item_id": pat[0], "name": pat[1], "live_c": pat[2], "base_c": base.get(pat[0]) or pat[2]}
        return {"source": "Vendor", "item_id": pat[0] if pat else None, "name": pat[1] if pat else None,
                "live_c": vendor_c or 0, "base_c": vendor_c or 0}
    if on_ah:
        return {"source": "AH", "item_id": pat[0], "name": pat[1], "live_c": pat[2], "base_c": base.get(pat[0]) or pat[2]}
    if learned_from in ("drop", "quest") or pat:
        return None
    return {"source": "Trainer?", "item_id": None, "name": None, "live_c": 0, "base_c": 0}


def solve(conn, house_id: int, profession: str, start: int, target: int, mode: str = "flat",
          max_overpay_pct: float = 25.0, baseline: str = "realm", rng_buffer_pct: float = 15.0) -> dict:
    mode = "recover" if mode in ("recover", "smart") else "flat"
    overpay_mult = 1 + max_overpay_pct / 100.0
    rng_mult = 1 + rng_buffer_pct / 100.0

    prof = conn.execute("SELECT profession_id FROM game.profession WHERE name = %s", (profession,)).fetchone()
    if not prof:
        return {"error": f"Unknown profession {profession}"}
    prof_id = prof[0]

    recs = conn.execute("""
        SELECT r.recipe_id, r.name, r.category, r.output_item_id, r.yield_min, r.yield_max,
               r.skill_learn, r.skill_yellow, r.skill_gray, r.cooldown OR r.name LIKE 'Transmute%%',
               c.cost_c, c.mats, o.vendor_sell_c, coalesce(r.learned_from, 'unknown')
        FROM game.recipe r
        LEFT JOIN calc.craft c ON c.house_id = %s AND c.recipe_id = r.recipe_id
        LEFT JOIN game.item o ON o.item_id = r.output_item_id
        WHERE r.profession_id = %s AND r.in_forever""", (house_id, prof_id)).fetchall()

    item_ids = {m["item_id"] for r in recs if r[11] for m in r[11]["reagents"]}  # every reagent of the profession
    names = {i: n for i, n in conn.execute("SELECT item_id, name FROM game.item WHERE item_id = ANY(%s)",
                                           (list(item_ids),))}
    stock = {i: q for i, q in conn.execute(
        "SELECT item_id, qty FROM market.price_latest WHERE house_id = %s AND item_id = ANY(%s)",
        (house_id, list(item_ids)))}
    if baseline == "region":
        base = {i: b for i, b in conn.execute(
            "SELECT item_id, region_c FROM calc.item_value WHERE house_id = %s AND item_id = ANY(%s)",
            (house_id, list(item_ids))) if b}
    else:
        base = {i: b for i, b in conn.execute(
            "SELECT item_id, avg_7d_c FROM calc.item_trend WHERE house_id = %s AND item_id = ANY(%s)",
            (house_id, list(item_ids))) if b}
    prefix = PATTERN_PREFIX.get(profession, "Pattern: ")
    patterns = {}
    for iid, name, market, vendor_c in conn.execute("""
            SELECT i.item_id, i.name, v.market_c, (i.meta->>'purchase_price_c')::bigint FROM game.item i
            LEFT JOIN calc.item_value v ON v.house_id = %s AND v.item_id = i.item_id
            WHERE i.class_id = 9 AND i.name LIKE %s""", (house_id, prefix + "%")):
        patterns[name[len(prefix):].lower()] = (iid, name, market, vendor_c)
    snap = conn.execute("SELECT max(seen_at) FROM market.price_latest WHERE house_id = %s AND source = 'blizzard'",
                        (house_id,)).fetchone()[0]
    snapshot_age_min = int((time.time() - snap.timestamp()) // 60) if snap else None

    makes = {}      # intermediate item -> (reagents, avg yield) for expanding the shopping list
    for (rid, name, cat, out, ymin, ymax, learn, yellow, gray, is_cd, cost, mats, vsell, _src) in recs:
        if out and mats and not is_cd:
            prev = makes.get(out)
            if prev is None or cost < prev[2]:
                makes[out] = (mats["reagents"], (ymin + ymax) / 2.0, cost)
    usable, cooldowns, no_skill, no_price, drop_only = [], [], 0, 0, []
    for (rid, name, cat, out, ymin, ymax, learn, yellow, gray, is_cd, cost, mats, vsell, learned_from) in recs:
        if learn is None or yellow is None or gray is None:
            no_skill += 1
            continue
        if gray <= start or learn >= target:
            continue
        if is_cd:
            cooldowns.append(name)
            continue
        if cost is None or not mats:
            no_price += 1
            continue
        pat = patterns.get(name.lower())
        pattern = pattern_source(learned_from, pat, base)
        if pattern is None:
            drop_only.append(name)
            continue
        avg_yield = (ymin + ymax) / 2.0
        mat_rows, base_total, over_cap, oos = [], 0, False, False
        for m in mats["reagents"]:
            unit = m["unit_c"]
            b = base.get(m["item_id"]) if m["how"] == "buy" else unit
            b = b or unit
            spiked = m["how"] == "buy" and unit > b * overpay_mult
            out_of_stock = m["how"] == "buy" and stock.get(m["item_id"], 0) <= 0
            over_cap |= spiked
            oos |= out_of_stock
            base_total += b * m["qty"]
            mat_rows.append({"item_id": m["item_id"], "name": names.get(m["item_id"], f"Item {m['item_id']}"),
                             "qty_per_craft": m["qty"], "live_c": unit, "base_c": b, "how": m["how"],
                             "source": {"buy": "AH", "vendor": "Vendor", "craft": "Crafted"}.get(m["how"], m["how"]),
                             "over_cap": spiked, "avail_qty": stock.get(m["item_id"], 0)})
        recovery = int((vsell or 0) * avg_yield) if mode == "recover" else 0
        usable.append({
            "recipe_id": rid, "name": name, "category": cat, "output_item_id": out, "yield_qty": avg_yield,
            "learn": learn, "yellow": yellow, "gray": gray,
            "live_craft_c": cost, "base_craft_c": int(base_total), "rec_unit_c": recovery,
            "over_cap": over_cap, "out_of_stock": oos, "mats": mat_rows,
            "pattern": pattern,
        })

    steps, gaps, learned = [], [], set()
    current = None
    for s in range(start, target):
        best = None
        current_cost = None
        for rec in usable:
            p = skill_up_chance(s, rec["learn"], rec["yellow"], rec["gray"])
            if p <= 0:
                continue
            crafts = (1.0 / p) * (1.0 if p >= 0.999 else rng_mult)
            cost = (rec["live_craft_c"] - rec["rec_unit_c"]) * crafts
            if rec["recipe_id"] not in learned and rec["pattern"]["live_c"]:
                span = max(1, min(target, rec["gray"]) - s)
                cost += rec["pattern"]["live_c"] / span
            key = (rec["out_of_stock"], rec["over_cap"], cost)
            if rec is current:
                current_cost = (key, crafts, rec)
            if best is None or key < best[0]:
                best = (key, crafts, rec)
        if best is None:
            gaps.append(s)
            continue
        # Fewer recipes to learn: stay on the current recipe unless switching saves
        # more than 10% of the point's cost and at least 50 copper.
        if (current_cost is not None and best[2] is not current and current_cost[0][:2] == best[0][:2]
                and current_cost[0][2] <= best[0][2] * SWITCH_MARGIN + SWITCH_MIN_C):
            best = current_cost
        current = best[2]
        learned.add(best[2]["recipe_id"])
        steps.append((s, best[2], best[1]))

    brackets = []
    for s, rec, crafts in steps:
        if brackets and brackets[-1]["rec"] is rec and brackets[-1]["to"] == s:
            brackets[-1]["to"] = s + 1
            brackets[-1]["raw"] += crafts
        else:
            brackets.append({"rec": rec, "from": s, "to": s + 1, "raw": crafts})

    shop, out_brackets, paid_patterns = {}, [], set()

    def add_to_shop(item_id, how, unit, qty, depth):
        """Raw materials to buy. Something this profession crafts along the way is
        expanded into its own materials (up to a few levels deep)."""
        if how == "craft" and item_id in makes and depth < 4:
            sub, avg_yield, _ = makes[item_id]
            for sm in sub:
                add_to_shop(sm["item_id"], sm["how"], sm["unit_c"], qty * sm["qty"] / avg_yield, depth + 1)
            return
        k = str(item_id)
        if k not in shop:
            b = (base.get(item_id) if how == "buy" else unit) or unit
            spiked = how == "buy" and unit > b * overpay_mult
            src = {"buy": "AH", "vendor": "Vendor", "craft": "Crafted"}.get(how, how)
            shop[k] = {"item_id": item_id, "name": names.get(item_id) or f"Item {item_id}", "source": src,
                       "qty_needed": 0.0, "unit_live_c": unit, "unit_base_c": b,
                       "max_buy_c": int(round(b * overpay_mult)) if how == "buy" else unit,
                       "overpay_pct": round((unit - b) / b * 100, 1) if b else 0.0,
                       "is_spiked": spiked, "avail_qty": stock.get(item_id, 0)}
        shop[k]["qty_needed"] += qty
    total_live = total_raw = total_base = 0
    for b in brackets:
        rec, n = b["rec"], max(1, math.ceil(b["raw"]))
        live, base_c = n * rec["live_craft_c"], n * rec["base_craft_c"]
        pat, pat_paid = rec["pattern"], 0
        if pat["live_c"] and rec["recipe_id"] not in paid_patterns:
            paid_patterns.add(rec["recipe_id"])
            pat_paid = pat["live_c"]
            live += pat_paid
            base_c += pat["base_c"]
            shop[f"pat:{pat['item_id']}"] = {
                "item_id": pat["item_id"], "name": pat["name"], "source": f"{pat['source']} Pattern", "qty_needed": 1,
                "unit_live_c": pat["live_c"], "unit_base_c": pat["base_c"],
                "max_buy_c": int(round(pat["base_c"] * overpay_mult)),
                "overpay_pct": round((pat["live_c"] - pat["base_c"]) / pat["base_c"] * 100, 1) if pat["base_c"] else 0.0,
                "is_spiked": pat["live_c"] > pat["base_c"] * overpay_mult, "avail_qty": None}
        recovered = int(n * rec["rec_unit_c"])
        net = live - recovered
        total_live += net
        total_raw += live
        total_base += base_c
        mats_out = []
        for m in rec["mats"]:
            need = n * m["qty_per_craft"]
            mats_out.append({"item_id": m["item_id"], "name": m["name"], "qty": need, "source": m["source"],
                             "unit_live_c": m["live_c"]})
            add_to_shop(m["item_id"], m["how"], m["live_c"], need, 0)
        out_brackets.append({
            "recipe_id": rec["recipe_id"], "item_id": rec["output_item_id"] or 0,
            "output_item_id": rec["output_item_id"] or 0, "name": rec["name"], "category": rec["category"],
            "from_skill": b["from"], "to_skill": b["to"], "est_crafts": n,
            "est_raw_c": live, "est_recovery_c": recovered, "recovery_tag": "Vendor" if recovered else "",
            "est_live_c": net, "est_base_c": base_c,
            "overpay_pct": round((live - base_c) / base_c * 100, 1) if base_c else 0.0,
            "over_cap": rec["over_cap"], "yield_qty": rec["yield_qty"],
            "pattern_source": pat["source"], "pattern_name": pat["name"], "pattern_item_id": pat["item_id"],
            "pattern_live_c": pat_paid, "mats": mats_out,
            "skill_colours": {"learn": rec["learn"], "yellow": rec["yellow"], "gray": rec["gray"]},
        })

    shopping = sorted(shop.values(), key=lambda x: (0 if "Pattern" in x["source"] else 1, -(x["unit_live_c"] * x["qty_needed"])))
    for m in shopping:
        m["qty_needed"] = math.ceil(m["qty_needed"] - 1e-9)
        m["subtotal_live_c"] = m["unit_live_c"] * m["qty_needed"]
        m["low_stock"] = m["source"] == "AH" and m["avail_qty"] is not None and 0 < m["avail_qty"] < m["qty_needed"]

    warnings = []
    if gaps:
        warnings.append({"code": "ROUTE_GAP", "severity": "danger",
                         "message": f"No usable recipe for {len(gaps)} skill point(s), first at {gaps[0]}. "
                                    "The route is incomplete there."})
    if any(b["pattern_source"] == "Trainer?" for b in out_brackets):
        warnings.append({"code": "TRAINER_ASSUMED", "severity": "info",
                         "message": "'Trainer?' recipes aren't listed on the wiki and have no pattern item, so "
                                    "they're assumed to be taught by your trainer."})
    if any(b["pattern_source"] == "Vendor" for b in out_brackets):
        warnings.append({"code": "VENDOR_PATTERNS", "severity": "info",
                         "message": "Vendor patterns use Blizzard's listed vendor price (unconfirmed in game). "
                                    "Some vendors need reputation or sell limited stock."})
    warnings.append({"code": "DATA_SOURCES", "severity": "info",
                     "message": "Skill colours come from the WoW: Forever client; learn levels and pattern sources "
                                "from Warcraft Wiki (CC BY-SA 4.0). Training fees aren't tracked yet."})
    if drop_only:
        warnings.append({"code": "DROP_PATTERNS_SKIPPED", "severity": "info",
                         "message": f"{len(drop_only)} recipes need a drop or quest pattern that isn't on this "
                                    "AH right now and were left out."})
    if cooldowns:
        warnings.append({"code": "COOLDOWNS_EXCLUDED", "severity": "info",
                         "message": "Cooldown crafts are left out of routes (" + ", ".join(sorted(set(cooldowns))[:4]) + ")."})
    if no_skill or no_price:
        warnings.append({"code": "RECIPES_SKIPPED", "severity": "info",
                         "message": f"Left out: {no_skill} recipes with no skill data, {no_price} with a reagent "
                                    "that has no usable price on this realm."})
    if mode == "recover":
        warnings.append({"code": "RECOVER_VENDOR_ONLY", "severity": "info",
                         "message": "Recover mode counts only vendor sell-back. AH resale needs sales-per-day data, "
                                    "which arrives with the v2 addon."})
    if snapshot_age_min is None or snapshot_age_min > 75:
        warnings.append({"code": "STALE_SYNC", "severity": "warning",
                         "message": "No recent AH snapshot for this realm." if snapshot_age_min is None else
                                    f"Prices for this realm are {snapshot_age_min} min old."})
    route_overpay = round((total_raw - total_base) / total_base * 100, 1) if total_base else 0.0
    if route_overpay > max_overpay_pct:
        spiked = [m["name"] for m in shopping if m["is_spiked"]][:3]
        warnings.append({"code": "PRICE_SPIKE", "severity": "danger",
                         "message": f"Route is +{route_overpay}% above the {baseline} baseline"
                                    + (f" (driven by {', '.join(spiked)})" if spiked else "") + "."})
    oos = [m["name"] for m in shopping if m["source"] == "AH" and not m["avail_qty"]]
    if oos:
        warnings.append({"code": "OUT_OF_STOCK", "severity": "danger",
                         "message": "Nothing listed right now for: " + ", ".join(oos[:4])})
    low = [f"{m['name']} (need {m['qty_needed']}, {m['avail_qty']} listed)" for m in shopping if m["low_stock"]]
    if low:
        warnings.append({"code": "LOW_STOCK", "severity": "info", "message": "Thin AH supply on: " + "; ".join(low[:4])})

    recovered_total = max(0, total_raw - total_live) if mode == "recover" else 0
    return {
        "mode": mode, "house_id": house_id, "profession": profession, "start_skill": start, "target_skill": target,
        "max_overpay_pct": max_overpay_pct, "baseline": baseline, "rng_buffer_pct": rng_buffer_pct,
        "snapshot_age_min": snapshot_age_min,
        "total_live_c": total_live, "total_raw_c": total_raw, "total_base_c": total_base,
        "total_recovery_c": recovered_total,
        "recovery_pct": round(recovered_total / total_raw * 100, 1) if total_raw else 0.0,
        "roi_pct": round((recovered_total - total_raw) / total_raw * 100, 1) if total_raw else 0.0,
        "route_overpay_pct": route_overpay, "warnings": warnings,
        "brackets": out_brackets, "shopping_list": shopping, "uncovered_skills": len(gaps),
        "excluded_cooldowns": sorted(set(cooldowns)),
    }
