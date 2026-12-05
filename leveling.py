#!/usr/bin/env python3
import json
import math
import sqlite3
import time
from typing import Any

import disenchant
import forever_obs
import vendor_staples
from forever_data import forever_recipe_filter

PATTERN_PREFIXES = {
    "Alchemy": "Recipe: ",
    "Blacksmithing": "Plans: ",
    "Cooking": "Recipe: ",
    "Enchanting": "Formula: ",
    "Engineering": "Schematic: ",
    "First Aid": "Manual: ",
    "Leatherworking": "Pattern: ",
    "Tailoring": "Pattern: ",
}



# Smart mode: how much of a crafted item the AH can absorb. TSM sold/day is region-wide; a WoW Forever
# region has ~8 houses (4 realm types x 2 factions), and a leveling route is sold off over about a week.
SELL_WINDOW_DAYS = 7
HOUSE_SHARE = 1 / 8


def ah_sellable_units(sold_per_day: float) -> int:
    """Units of one item a single house can realistically sell within SELL_WINDOW_DAYS."""
    return int(max(0.0, sold_per_day) * SELL_WINDOW_DAYS * HOUSE_SHARE)


def capped_recovery(units: int, detail: dict) -> tuple[int, str]:
    """Smart-mode resale for `units` crafted items: AH only up to what the market absorbs,
    the rest disenchanted or vendored (whichever is worth more)."""
    if not detail or units <= 0:
        return 0, ""
    ah_item, alt_item = detail.get("ah_item", 0.0), detail.get("alt_item", 0.0)
    alt_tag = detail.get("alt_tag", "")
    ah_units = min(units, ah_sellable_units(detail.get("spd", 0.0))) if ah_item > alt_item else 0
    total = ah_units * ah_item + (units - ah_units) * alt_item
    if ah_units and ah_units < units and alt_item > 0:
        tag = f"AH+{alt_tag}"
    elif ah_units:
        tag = "AH"
    else:
        tag = alt_tag if alt_item > 0 else ""
    return int(total), tag


COOLDOWN_EXACT = {
    "mooncloth",
    "refined deeprock salt",
    "salt shaker",
    "cured rugged hide",
}

def _is_cooldown_recipe(name: str) -> bool:
    n = (name or "").strip().lower()
    if not n:
        return False
    if n in COOLDOWN_EXACT:
        return True
    if n.startswith("transmute:"):
        return True
    return False


def _skill_up_prob(skill: int, learn: int, yellow: int, green: int, gray: int) -> float:
    """Chance one craft gives a skill point (Classic-era formula).

    Orange (below yellow): 100%. From yellow up to gray the chance falls linearly:
    (gray - skill) / (gray - yellow), i.e. ~50% at green and ~1/(gray-yellow) one point below gray.
    """
    if skill < learn or skill >= gray:
        return 0.0
    if skill < yellow:
        return 1.0
    return max(0.0, (gray - skill) / max(1, gray - yellow))


def solve_leveling(
    conn: sqlite3.Connection,
    house_id: int,
    region: str,
    profession: str,
    start: int = 1,
    target: int = 300,
    max_overpay_pct: float = 25.0,
    baseline: str = "realm",
    rng_buffer_pct: float = 15.0,
    mode: str = "cheapest",
    snapshot_only: bool = False,
) -> dict[str, Any]:
    mode = "smart" if str(mode or "").lower() == "smart" else "cheapest"
    conn.row_factory = sqlite3.Row
    now_ts = int(time.time())

    # 1. Latest live AH prices & supply for this house
    max_ts_row = conn.execute(
        "SELECT MAX(ts) AS max_ts FROM hourly_ticks WHERE house_id = ?", (house_id,)
    ).fetchone()
    max_ts = int(max_ts_row["max_ts"] or 0) if max_ts_row else 0
    snapshot_age_min = round((now_ts - max_ts) / 60.0, 1) if max_ts else None

    live_map: dict[int, dict[str, int]] = {}
    if max_ts:
        for r in conn.execute(
            """
            SELECT item_id, p5_copper, min_copper, total_qty
            FROM hourly_ticks
            WHERE house_id = ? AND ts = ?
            """,
            (house_id, max_ts),
        ):
            price = int(r["p5_copper"] or r["min_copper"] or 0)
            live_map[int(r["item_id"])] = {
                "price": price,
                "qty": int(r["total_qty"] or 0),
            }

    # 2. 7-Day Realm Avg (daily_ohlc) + TSM Realm & Region fallbacks
    realm_7d: dict[int, int] = {}
    for r in conn.execute(
        """
        SELECT item_id, CAST(AVG(close_c) AS INTEGER) AS avg_7d
        FROM daily_ohlc
        WHERE house_id = ? AND day >= date('now', '-7 days') AND close_c > 0
        GROUP BY item_id
        """,
        (house_id,),
    ):
        if r["avg_7d"] and int(r["avg_7d"]) > 0:
            realm_7d[int(r["item_id"])] = int(r["avg_7d"])

    realm_mv: dict[int, int] = {}
    for r in conn.execute(
        "SELECT item_id, market_value, historical FROM tsm_realm WHERE house_id = ?",
        (house_id,),
    ):
        mv = int(r["market_value"] or r["historical"] or 0)
        if mv > 0:
            realm_mv[int(r["item_id"])] = mv

    region_mv: dict[int, int] = {}
    sale_rate_map: dict[int, float] = {}
    sold_day_map: dict[int, float] = {}
    reg_cols = {r[1] for r in conn.execute("PRAGMA table_info(tsm_region)")}
    sel_cols = ["item_id", "market_value", "historical"]
    for c in ("avg_sale_price", "sold_per_day", "sale_rate"):
        if c in reg_cols:
            sel_cols.append(c)
    for r in conn.execute(
        f"SELECT {', '.join(sel_cols)} FROM tsm_region WHERE region = ?",
        (region,),
    ):
        iid = int(r["item_id"])
        mv = int(r["market_value"] or (r["avg_sale_price"] if "avg_sale_price" in reg_cols else 0) or r["historical"] or 0)
        if mv > 0:
            region_mv[iid] = mv
        if "sale_rate" in reg_cols and r["sale_rate"]:
            sr = float(r["sale_rate"])
            sale_rate_map[iid] = max(0.0, min(1.0, sr / 100.0 if sr > 1.0 else sr))
        if "sold_per_day" in reg_cols and r["sold_per_day"]:
            sold_day_map[iid] = max(0.0, float(r["sold_per_day"]))

    # Enchanting material prices for DE expected value (see disenchant.py for the odds source)
    disenchant.refresh_observations(conn)   # pick up newly logged Forever DE results (TTL-cached)
    de_mat_ids = disenchant.known_mat_ids()   # incl. Forever-only enchanting materials
    de_prices: dict[int, int] = {}
    for mid in de_mat_ids:
        p_live = live_map.get(mid, {}).get("price", 0)
        p_base = realm_7d.get(mid) or realm_mv.get(mid) or region_mv.get(mid) or 0
        if p_live <= 0:
            eff = 0 if snapshot_only else p_base          # no live listing: TSM / 7-day baseline
        elif snapshot_only or p_base <= 0 or p_live <= p_base * 1.5:
            eff = p_live
        else:
            eff = p_base                                   # live price spiked >50% over baseline
        if eff > 0:
            de_prices[mid] = int(eff)

    def estimate_recovery_unit_c(r_row: sqlite3.Row, yld_qty: int) -> tuple[int, str, dict]:
        if mode != "smart":
            return 0, "", {}
        out_id = int(r_row["output_item_id"] or 0)
        if out_id <= 0:
            return 0, "", {}
        cat = str(r_row["category"] or "").lower()
        rname = str(r_row["name"] or "").lower()
        v_row = conn.execute("SELECT price_copper FROM vendor_prices WHERE lower(name) = lower(?)", (rname,)).fetchone()
        vendor_c = int(v_row["price_copper"]) if v_row and v_row["price_copper"] else 0

        # 1) AH resale value (after 5% AH cut, weighted by sale_rate / turnover)
        ah_live = live_map.get(out_id, {}).get("price", 0)
        ah_base = realm_7d.get(out_id) or realm_mv.get(out_id) or region_mv.get(out_id) or 0
        ah_price = ah_live if snapshot_only else (min(ah_live, int(ah_base * 1.35)) if (ah_live > 0 and ah_base > 0) else (ah_live or ah_base))
        sr = sale_rate_map.get(out_id, 0.0)
        spd = sold_day_map.get(out_id, 0.0)
        if sr <= 0.0 and spd > 0:
            sr = min(0.75, 0.05 + (spd / 20.0))
        ah_recovery_c = 0
        if ah_price > 0 and sr >= 0.03:
            # Conservative liquidity weight so slow items don't look like instant gold
            turn_weight = min(0.90, sr * 0.90)
            ah_recovery_c = int(ah_price * yld_qty * 0.95 * turn_weight)

        # 2) Disenchant EV. Prefer real Blizzard iLvl/quality/class; fall back to name/category heuristics.
        de_recovery_c = 0
        # WoW Forever item data only (iLvl/quality/class from the Forever catalog); no guessing from names
        bmeta = item_meta_map.get(out_id)
        de_kind, ilvl = None, 0
        if bmeta:
            de_kind, _why = disenchant.classify(bmeta)
            ilvl = int(bmeta.get("ilvl") or 0)
        if de_kind and de_prices and disenchant.find_band(de_kind, ilvl):
            ev_c, _sd = disenchant.expected_value(de_kind, ilvl, de_prices)   # blended Forever-observed + Classic prior
            de_recovery_c = int(ev_c * yld_qty)

        best_rec, tag = 0, ""
        if de_recovery_c > best_rec:
            best_rec, tag = de_recovery_c, "DE"
        if ah_recovery_c > best_rec:
            best_rec, tag = ah_recovery_c, "AH"
        if vendor_c * yld_qty > best_rec:
            best_rec, tag = vendor_c * yld_qty, "Vendor"
        alt_item, alt_tag = (de_recovery_c / yld_qty, "DE") if de_recovery_c >= vendor_c * yld_qty else (float(vendor_c), "Vendor")
        detail = {"ah_item": ah_recovery_c / yld_qty, "alt_item": alt_item, "alt_tag": alt_tag if alt_item > 0 else "",
                  "spd": spd}
        return max(0, best_rec), tag, detail

    # 3. Vendor prices & Pattern item lookup
    # Vendor-sold items: what WoW Forever players saw at vendors (opt-in logging) is authoritative.
    # The old name list (vendor_prices) is only a fallback for items nobody has logged yet.
    forever_vendor = forever_obs.vendor_items(conn)
    vendors: dict[str, int] = {
        r["name"].lower(): int(r["price_copper"])
        for r in conn.execute("SELECT name, price_copper FROM vendor_prices")
    }
    item_cols = {r[1] for r in conn.execute("PRAGMA table_info(items)")}
    qual_col = next((c for c in ("quality", "item_quality", "rarity") if c in item_cols), None)
    item_by_name: dict[str, tuple[int, str]] = {}
    pattern_items: dict[tuple[str, str], tuple[int, str]] = {}
    item_quality_map: dict[int, int] = {}
    item_meta_map: dict[int, dict] = {}   # authoritative Blizzard WoW Forever meta (src == "bnet_forever"): ilvl, class_id, quality_type
    has_meta = "meta_json" in item_cols
    extra = []
    if qual_col:
        extra.append(qual_col)
    if has_meta:
        extra.append("meta_json")
    q_sql = "SELECT item_id, name" + (", " + ", ".join(extra) if extra else "") + " FROM items"
    qual_name_map = {"POOR": 0, "COMMON": 1, "UNCOMMON": 2, "RARE": 3, "EPIC": 4, "LEGENDARY": 5}
    for r in conn.execute(q_sql):
        iid = int(r["item_id"])
        item_by_name[r["name"].lower()] = (iid, r["name"])
        qval = None
        meta = None
        if has_meta and r["meta_json"]:
            try:
                meta = json.loads(r["meta_json"])
            except Exception:
                meta = None
            if isinstance(meta, dict) and meta.get("src") == "bnet_forever":
                item_meta_map[iid] = meta  # authoritative ilvl/class, independent of where quality comes from
                # WoW Forever pattern items: item class "Recipe" (9), subclass = profession, "Prefix: Recipe Name"
                if meta.get("class_id") == 9 and ": " in (r["name"] or ""):
                    pattern_items[(str(meta.get("subclass") or "").lower(),
                                   r["name"].split(": ", 1)[1].strip().lower())] = (iid, r["name"])
        if qual_col and r[qual_col] is not None:
            qval = r[qual_col]
        elif isinstance(meta, dict):
            raw_q = meta.get("quality") or meta.get("quality_id") or meta.get("rarity")
            if isinstance(raw_q, dict):
                raw_q = raw_q.get("type") or raw_q.get("name") or raw_q.get("id")
            qval = raw_q
        if isinstance(qval, str):
            qval = qual_name_map.get(qval.strip().upper(), qval)
        if qval is not None:
            try:
                item_quality_map[iid] = int(qval)
            except Exception:
                pass

    # 4. Load candidate recipes with valid skill brackets
    recs = conn.execute(
        """
        SELECT recipe_id, name, profession, category, learn_skill, yellow_skill,
               green_skill, gray_skill, output_item_id, yield_qty, reagents_json
        FROM master_recipes
        WHERE lower(profession) = lower(?)
          AND gray_skill > 1
          AND gray_skill > ?
          AND learn_skill < ?
          AND UPPER(COALESCE(category, '')) != 'SEASON OF DISCOVERY'
        ORDER BY learn_skill ASC
        """,
        (profession, start, target),
    ).fetchall()
    _in_forever = forever_recipe_filter(conn)  # e.g. Season of Discovery: output/reagent doesn't exist in WoW Forever
    recs = [r for r in recs if _in_forever(r)]

    overpay_mult = 1.0 + (max_overpay_pct / 100.0)
    rng_mult = 1.0 + (rng_buffer_pct / 100.0)

    def price_reagent(reg: dict[str, Any]) -> dict[str, Any] | None:
        rname = reg.get("name") or ""
        rid = reg.get("item_id") or (item_by_name.get(rname.lower()) or (None,))[0]
        v_src = "Vendor"
        v_price = forever_vendor.get(int(rid)) if rid else None
        if v_price is None:
            v_price = vendors.get(rname.lower())
            v_src = "Vendor (unverified)"
        if v_price is not None and rid and not vendor_staples.is_staple(rname):
            # Unlimited staples (thread, dye, vials, flux, spices) never lose to the AH:
            # stock can't run out, so the vendor price is what the material costs.
            li = live_map.get(int(rid))
            if li and 0 < li["price"] < v_price and li["qty"] > 0:
                v_price = None  # AH is cheaper right now
        if v_price is not None:
            return {
                "item_id": rid,
                "name": rname,
                "source": v_src,
                "live_c": v_price,
                "base_c": v_price,
                "avail_qty": 999999,
                "over_cap": False,
                "out_of_stock": False,
            }
        if not rid:
            return None
        rid = int(rid)
        live_info = live_map.get(rid)
        live_c = live_info["price"] if live_info else 0
        avail_qty = live_info["qty"] if live_info else 0

        if snapshot_only:
            base_c = live_c
        elif baseline == "region":
            base_c = region_mv.get(rid) or realm_mv.get(rid) or live_c
        else:
            base_c = realm_7d.get(rid) or realm_mv.get(rid) or region_mv.get(rid) or live_c

        if live_c <= 0 and (snapshot_only or base_c <= 0):
            return None
        out_of_stock = (avail_qty <= 0 or live_c <= 0)
        if live_c <= 0 and not snapshot_only:
            live_c = base_c

        over_cap = False if snapshot_only else ((base_c > 0) and (live_c > int(base_c * overpay_mult)))
        return {
            "item_id": rid,
            "name": rname,
            "source": "AH",
            "live_c": live_c,
            "base_c": base_c,
            "avail_qty": avail_qty,
            "over_cap": over_cap,
            "out_of_stock": out_of_stock,
        }

    def resolve_pattern(prof: str, rec_name: str) -> dict[str, Any]:
        # 1) WoW Forever players saw a trainer teach it: verified, cost = training fee
        tr = forever_obs.trainer_recipe(conn, prof, rec_name)
        if tr is not None:
            return {
                "source": "Trainer", "item_id": None, "name": f"Training: {rec_name}",
                "live_c": tr[1], "base_c": tr[1], "avail_qty": 999999,
                "over_cap": False, "out_of_stock": False, "learn_skill": tr[0],
            }
        # 2) A pattern item for it exists in the WoW Forever item catalog
        hit = pattern_items.get((prof.lower(), rec_name.lower()))
        pref = PATTERN_PREFIXES.get(prof, "")
        pat_key = hit[1].lower() if hit else (pref + rec_name).lower()
        if hit is None and pref:
            # Without a pattern prefix the lookup would match the crafted item itself (e.g. a smelted bar
            # priced as its own "pattern"), so only look patterns up by name for professions that have them.
            hit = item_by_name.get(pat_key)
        v_price = forever_vendor.get(hit[0]) if hit else None
        if v_price is None and (hit or pref):
            v_price = vendors.get(pat_key)

        if v_price is not None:
            return {
                "source": "Vendor",
                "item_id": hit[0] if hit else None,
                "name": hit[1] if hit else (pref + rec_name),
                "live_c": v_price,
                "base_c": v_price,
                "avail_qty": 999999,
                "over_cap": False,
                "out_of_stock": False,
            }
        if hit is not None:
            pid, pname = hit
            live_info = live_map.get(pid)
            live_c = live_info["price"] if live_info else 0
            avail_qty = live_info["qty"] if live_info else 0
            if baseline == "region":
                base_c = region_mv.get(pid) or realm_mv.get(pid) or live_c
            else:
                base_c = realm_7d.get(pid) or realm_mv.get(pid) or region_mv.get(pid) or live_c

            out_of_stock = (avail_qty <= 0 or live_c <= 0)
            if live_c <= 0:
                live_c = base_c
            over_cap = (base_c > 0) and (live_c > int(base_c * overpay_mult))
            return {
                # A pattern with no AH listings or price history is a drop you have to find yourself
                "source": "AH" if live_c > 0 else "Drop",
                "item_id": pid,
                "name": pname,
                "live_c": live_c,
                "base_c": base_c,
                "avail_qty": avail_qty,
                "over_cap": over_cap,
                "out_of_stock": out_of_stock,
            }

        # No trainer sighting yet and no pattern item in the Forever catalog: almost certainly trainer-taught,
        # but unconfirmed until an opted-in player opens that trainer.
        return {
            "source": "Trainer?",
            "item_id": None,
            "name": None,
            "live_c": 0,
            "base_c": 0,
            "avail_qty": 999999,
            "over_cap": False,
            "out_of_stock": False,
        }

    # Pre-evaluate recipe unit craft costs + pattern acquisition
    parsed_recs = []
    excluded_cooldowns: list[str] = []
    skipped_no_skill = 0
    for r in recs:
        try:
            lv = [int(r[k]) for k in ("learn_skill", "yellow_skill", "green_skill", "gray_skill")]
        except (TypeError, ValueError):
            skipped_no_skill += 1   # skill levels unknown (placeholders cleared): can't place it in a route
            continue
        if not (lv[0] <= lv[1] <= lv[2] <= lv[3]):
            skipped_no_skill += 1
            continue
        if _is_cooldown_recipe(r["name"]):
            excluded_cooldowns.append(r["name"])
            continue
        try:
            regs = json.loads(r["reagents_json"] or "[]")
        except Exception:
            continue
        if not regs:
            continue

        live_total = 0
        base_total = 0
        any_over_cap = False
        any_out_of_stock = False
        mat_details = []
        valid = True
        for reg in regs:
            p = price_reagent(reg)
            if p is None:
                valid = False
                break
            qty = int(reg.get("qty") or 1)
            live_total += p["live_c"] * qty
            base_total += p["base_c"] * qty
            if p["over_cap"]:
                any_over_cap = True
            if p["out_of_stock"]:
                any_out_of_stock = True
            mat_details.append({**p, "qty_per_craft": qty})

        if not valid or live_total <= 0:
            continue

        pat = resolve_pattern(r["profession"], r["name"])
        yld_q = max(1, int(r["yield_qty"] or 1))
        rec_unit_c, rec_tag, rec_detail = estimate_recovery_unit_c(r, yld_q)
        parsed_recs.append({
            "recipe_id": r["recipe_id"],
            "name": r["name"],
            "category": r["category"],
            "learn": int(r["learn_skill"]),
            "yellow": int(r["yellow_skill"]),
            "green": int(r["green_skill"]),
            "gray": int(r["gray_skill"]),
            "output_item_id": r["output_item_id"],
            "yield_qty": yld_q,
            "rec_unit_c": rec_unit_c,
            "rec_tag": rec_tag,
            "rec_detail": rec_detail,
            "live_craft_c": live_total,
            "base_craft_c": base_total,
            "any_over_cap": any_over_cap,
            "any_out_of_stock": any_out_of_stock,
            "pattern": pat,
            "mats": mat_details,
        })

    # 5. Step-by-step cost-per-point solver with amortized pattern cost & auto-pivot
    steps = []
    gaps = []
    learned_recipes: set[int] = set()

    for s in range(start, target):
        candidates = []
        for rec in parsed_recs:
            prob = _skill_up_prob(s, rec["learn"], rec["yellow"], rec["green"], rec["gray"])
            if prob <= 0:
                continue
            exp_crafts = (1.0 / prob) * (1.0 if prob >= 0.999 else rng_mult)
            if mode == "smart":
                # net cost per craft x crafts per point, for losses and profits alike
                exp_cost = (rec["live_craft_c"] - rec["rec_unit_c"]) * exp_crafts
            else:
                exp_cost = rec["live_craft_c"] * exp_crafts

            pat = rec["pattern"]
            already_learned = rec["recipe_id"] in learned_recipes
            eff_oos = rec["any_out_of_stock"] or (pat["out_of_stock"] and not already_learned)
            eff_over_cap = rec["any_over_cap"] or (pat["over_cap"] and not already_learned)

            if already_learned or pat["live_c"] <= 0:
                amort_pat = 0.0
            else:
                span = max(1, min(20, min(target, rec["green"]) - s))
                amort_pat = pat["live_c"] / span

            candidates.append((eff_oos, eff_over_cap, exp_cost + amort_pat, exp_crafts, rec))

        if not candidates:
            gaps.append(s)
            continue

        candidates.sort(key=lambda x: (x[0], x[1], x[2]))
        eff_oos, eff_over_cap, _, exp_crafts, best = candidates[0]
        learned_recipes.add(best["recipe_id"])
        steps.append((s, best, exp_crafts, eff_over_cap))

    # 6. Merge consecutive skill points into brackets & aggregate shopping list
    brackets = []
    agg_mats: dict[str, dict[str, Any]] = {}
    counted_patterns: set[int] = set()

    for s, rec, exp_crafts, over_cap in steps:
        if brackets and brackets[-1]["recipe_id"] == rec["recipe_id"] and brackets[-1]["to_skill"] == s:
            b = brackets[-1]
            b["to_skill"] = s + 1
            b["_raw_crafts"] += exp_crafts
            b["over_cap"] = b["over_cap"] or over_cap
        else:
            brackets.append({
                "recipe_id": rec["recipe_id"],
                "name": rec["name"],
                "category": rec["category"],
                "from_skill": s,
                "to_skill": s + 1,
                "output_item_id": rec["output_item_id"],
                "yield_qty": rec["yield_qty"],
                "live_craft_c": rec["live_craft_c"],
                "base_craft_c": rec["base_craft_c"],
                "over_cap": over_cap,
                "_raw_crafts": exp_crafts,
                "rec_unit_c": rec["rec_unit_c"],
                "rec_tag": rec["rec_tag"],
                "_rec_detail": rec["rec_detail"],
                "_mats": rec["mats"],
                "_pattern": rec["pattern"],
            })

    total_live_c = 0
    total_raw_c = 0
    total_base_c = 0
    clean_brackets = []

    for b in brackets:
        crafts = max(1, math.ceil(b["_raw_crafts"]))
        live_c = crafts * b["live_craft_c"]
        base_c = crafts * b["base_craft_c"]

        pat = b["_pattern"]
        pat_live_c = 0
        pat_base_c = 0
        if pat["source"] in ("AH", "Vendor", "Trainer") and pat["live_c"] > 0 and b["recipe_id"] not in counted_patterns:
            counted_patterns.add(b["recipe_id"])
            pat_live_c = pat["live_c"]
            pat_base_c = pat["base_c"]
            live_c += pat_live_c
            base_c += pat_base_c

            pk = f"pat:{pat['item_id']}" if pat["item_id"] else f"patv:{pat['name'].lower()}"
            if not pat["item_id"]:
                pk = f"train:{b['recipe_id']}"
            max_buy = int(round(pat["base_c"] * overpay_mult)) if pat["source"] == "AH" else pat["live_c"]
            pct = round(((pat["live_c"] - pat["base_c"]) / pat["base_c"]) * 100.0, 1) if pat["base_c"] > 0 else 0.0
            agg_mats[pk] = {
                "item_id": pat["item_id"],
                "name": pat["name"],
                "source": "Training fee" if pat["source"] == "Trainer" else f"{pat['source']} Pattern",
                "qty_needed": 1,
                "unit_live_c": pat["live_c"],
                "unit_base_c": pat["base_c"],
                "max_buy_c": max_buy,
                "overpay_pct": pct,
                "is_spiked": pat["over_cap"],
                "avail_qty": pat["avail_qty"],
            }

        if mode == "smart":
            # AH resale capped by how many of this item the market can absorb; the rest is DE'd/vendored
            rec_total_c, cap_tag = capped_recovery(crafts * b["yield_qty"], b.get("_rec_detail") or {})
            b["rec_tag"] = cap_tag
        else:
            rec_total_c = 0
        net_live_c = live_c - rec_total_c
        total_live_c += net_live_c
        total_raw_c += live_c
        total_base_c += base_c
        b_overpay = round(((live_c - base_c) / base_c) * 100.0, 1) if base_c > 0 else 0.0

        b_mats = []
        for m in b["_mats"]:
            need = crafts * m["qty_per_craft"]
            b_mats.append({
                "item_id": m["item_id"],
                "name": m["name"],
                "qty": need,
                "source": m["source"],
                "unit_live_c": m["live_c"],
            })
            k = str(m["item_id"]) if m["item_id"] else f"v:{m['name'].lower()}"
            if k not in agg_mats:
                max_buy = int(round(m["base_c"] * overpay_mult)) if m["source"] == "AH" else m["live_c"]
                pct = round(((m["live_c"] - m["base_c"]) / m["base_c"]) * 100.0, 1) if m["base_c"] > 0 else 0.0
                agg_mats[k] = {
                    "item_id": m["item_id"],
                    "name": m["name"],
                    "source": m["source"],
                    "qty_needed": 0,
                    "unit_live_c": m["live_c"],
                    "unit_base_c": m["base_c"],
                    "max_buy_c": max_buy,
                    "overpay_pct": pct,
                    "is_spiked": m["over_cap"],
                    "avail_qty": m["avail_qty"],
                }
            agg_mats[k]["qty_needed"] += need

        clean_brackets.append({
            "item_id": b.get("item_id") or b.get("output_item_id") or b.get("craft_item_id") or 0,
            "output_item_id": b.get("output_item_id") or b.get("item_id") or 0,
            "recipe_id": b["recipe_id"],
            "name": b["name"],
            "category": b["category"],
            "from_skill": b["from_skill"],
            "to_skill": b["to_skill"],
            "est_crafts": crafts,
            "est_raw_c": live_c,
            "est_recovery_c": rec_total_c,
            "recovery_tag": b.get("rec_tag", ""),
            "est_live_c": net_live_c,
            "est_base_c": base_c,
            "overpay_pct": b_overpay,
            "over_cap": b["over_cap"],
            "yield_qty": b["yield_qty"],
            "pattern_source": pat["source"],
            "pattern_name": pat["name"],
            "pattern_item_id": pat["item_id"],
            "pattern_live_c": pat_live_c,
            "mats": b_mats,
        })

    shopping_list = sorted(
        agg_mats.values(),
        key=lambda x: (
            0 if "Pattern" in x["source"] else (1 if x["source"] == "AH" else 2),
            -(x["unit_live_c"] * x["qty_needed"]),
        ),
    )
    for m in shopping_list:
        m["subtotal_live_c"] = m["unit_live_c"] * m["qty_needed"]
        # A staple with no vendor price yet still falls through to the AH, but how
        # many are listed there says nothing about whether you can buy it.
        m["low_stock"] = (
            m["source"].startswith("AH")
            and (m["avail_qty"] < m["qty_needed"])
            and not vendor_staples.is_staple(m["name"])
        )

    ah_ids = [f"i:{m['item_id']}" for m in shopping_list if m["source"].startswith("AH") and m["item_id"]]
    tsm_shopping_string = ",".join(ah_ids)

    # 7. Guardrails & Warnings
    warnings = []
    unverified = sorted({b["name"] for b in clean_brackets if b["pattern_source"] == "Trainer?"})
    if unverified:
        warnings.append({
            "code": "PATTERN_UNVERIFIED",
            "severity": "info",
            "message": ("Recipes marked 'Trainer?' are assumed to be taught by your trainer, but we couldn't confirm "
                        "it. If one needs a pattern you don't have, pick the next recipe in the guide for that range."),
        })
    if skipped_no_skill:
        warnings.append({
            "code": "SKILL_DATA_MISSING",
            "severity": "info",
            "message": f"{skipped_no_skill} recipes were left out because their skill levels aren't known yet.",
        })
    if excluded_cooldowns:
        uniq_cd = sorted(set(excluded_cooldowns))
        sample = ", ".join(uniq_cd[:4]) + ("..." if len(uniq_cd) > 4 else "")
        warnings.append({
            "code": "COOLDOWNS_EXCLUDED",
            "severity": "info",
            "message": f"Cooldown-gated crafts are excluded from leveling routes ({sample}).",
        })
    if snapshot_age_min is None or snapshot_age_min > 75.0:
        warnings.append({
            "code": "STALE_SYNC",
            "severity": "warning",
            "message": (
                f"Prices for this house were last pulled {snapshot_age_min} min ago. "
                "Consider waiting for the next hourly sync before buying bulk mats."
                if snapshot_age_min is not None
                else "No recent AH snapshot found for this house."
            ),
        })

    route_overpay_pct = round(((total_raw_c - total_base_c) / total_base_c) * 100.0, 1) if total_base_c > 0 else 0.0
    spiked_mats = [m["name"] for m in shopping_list if m["is_spiked"]]
    if route_overpay_pct > max_overpay_pct or route_overpay_pct >= 25.0:
        drivers = ", ".join(spiked_mats[:3]) if spiked_mats else "multiple reagents"
        warnings.append({
            "code": "PRICE_SPIKE",
            "severity": "danger" if route_overpay_pct > max_overpay_pct else "warning",
            "message": (
                f"Total route is +{route_overpay_pct}% above {baseline} baseline "
                f"(driven by {drivers}). Consider waiting for a restock or next sync."
            ),
        })

    oos_mats = [m["name"] for m in shopping_list if m["source"].startswith("AH") and m["avail_qty"] <= 0]
    if oos_mats:
        warnings.append({
            "code": "OUT_OF_STOCK",
            "severity": "danger",
            "message": "No live AH listings (used TSM fallback) for: " + ", ".join(oos_mats[:4]),
        })

    low_stock_mats = [
        f"{m['name']} (need {m['qty_needed']}, {m['avail_qty']} listed)"
        for m in shopping_list
        if m["low_stock"] and m["avail_qty"] > 0
    ]
    if low_stock_mats:
        warnings.append({
            "code": "LOW_STOCK",
            "severity": "info",
            "message": "Thin AH supply on: " + "; ".join(low_stock_mats[:4]),
        })

    total_recovery_c = max(0, total_raw_c - total_live_c) if mode == "smart" else 0
    recovery_pct = round((total_recovery_c / total_raw_c) * 100.0, 1) if total_raw_c > 0 else 0.0
    roi_pct = round(((total_recovery_c - total_raw_c) / total_raw_c) * 100.0, 1) if total_raw_c > 0 else 0.0

    if mode == "smart" and total_raw_c >= 1500000 and total_live_c < 0 and roi_pct < 15.0:
        warnings.append({
            "code": "THIN_MARGIN",
            "severity": "warning",
            "message": (
                f"High capital risk: projected +{roi_pct}% ROI on a large upfront buy-in "
                f"({total_raw_c // 10000}g outlay). Minor AH price drops could erase profit."
            ),
        })

    return {
        "mode": mode,
        "total_raw_c": total_raw_c,
        "total_recovery_c": total_recovery_c,
        "recovery_pct": recovery_pct,
        "roi_pct": roi_pct,
        "excluded_cooldowns": sorted(set(excluded_cooldowns)),
        "house_id": house_id,
        "region": region,
        "profession": profession,
        "start_skill": start,
        "target_skill": target,
        "max_overpay_pct": max_overpay_pct,
        "baseline": baseline,
        "rng_buffer_pct": rng_buffer_pct,
        "snapshot_age_min": snapshot_age_min,
        "total_live_c": total_live_c,
        "total_base_c": total_base_c,
        "route_overpay_pct": route_overpay_pct,
        "warnings": warnings,
        "tsm_shopping_string": tsm_shopping_string,
        "brackets": clean_brackets,
        "shopping_list": shopping_list,
        "uncovered_skills": len(gaps),
    }
