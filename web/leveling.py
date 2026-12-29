"""Profession leveling routes (start skill to target, up to 300) from v2 data.

How a route is planned
  * Skill-up chance per craft: orange (learn <= skill < yellow) 100%; from
    yellow to gray (gray - skill) / (gray - yellow), the long-standing WoW
    formula; 0 at gray or before the recipe can be learned.
  * Expected crafts per point = 1 / chance, plus a bad-luck buffer (default
    15%) on anything that is not orange.
  * Two routes are planned and the cheaper one (as priced below) is shown:
      - point by point: each skill point goes to the recipe with the lowest
        expected cost for that point, a pattern spread over the points it can
        still cover; it stays on its current recipe unless another is over 10%
        cheaper for the point and saves enough copper (50c at skill 300, scaled
        down with skill), so there are fewer to learn;
      - whole runs: the cheapest set of recipe runs over every stretch of skill
        each recipe covers, pattern paid once per run (it sees a cheaper recipe
        that opens later, which point by point can't).
    server/audit_math.py checks the result against its own exhaustive search.
  * An AH pattern counts only if it is listed in the latest data drop at no
    more than 10% over its rolling 7-day average (or, with no history on this
    realm, the region average); otherwise the route takes whatever is cheaper.
  * Recipes the player skips (a vendor pattern that's often out of stock, say)
    are left out and the route is planned without them.
  * Craft costs come from the engine (calc.craft). A material the engine would
    craft is only crafted once the route's skill reaches its recipe's learn
    level; before that it is bought (or the recipe waits).
  * Materials crafted along the way (bolts, bars, leather) are kept and used by
    later steps. When choosing recipes, such a material is valued at what the
    route would otherwise pay for it, but only up to the amount later steps use;
    beyond that it is worth only its resale (recover mode) or nothing (flat).

Modes
  flat     cost only; leftovers are listed with their value, not subtracted
  recover  cost minus leftovers sold: on the AH for deep, steady markets
           (confidence 0.9+, ~100+ listed, not Bind on Pickup), else to a vendor

Left out, and said so in the warnings: cooldown recipes, recipes with no skill
data, recipes without a usable price, drop / quest patterns not listed on this
AH right now, and recipes not known to be in WoW: Forever.

load() reads the database; plan() is pure and is what the tests exercise.
"""
from __future__ import annotations

import math
import time
from collections import defaultdict

PATTERN_PREFIX = {
    "Alchemy": "Recipe: ", "Blacksmithing": "Plans: ", "Cooking": "Recipe: ", "Enchanting": "Formula: ",
    "Engineering": "Schematic: ", "First Aid": "Manual: ", "Leatherworking": "Pattern: ", "Tailoring": "Pattern: ",
}
AH_CUT = 0.05
MIN_CONFIDENCE = 0.3      # same floor the engine uses for a usable price
LIQUID_CONFIDENCE = 0.9   # a crafted item counts as easy to resell on the AH when its price is
LIQUID_QTY = 100          # trustworthy and about 100+ are listed on average
PATTERN_MAX_OVER_7D = 0.10  # an AH pattern counts only if listed now at most 10% over its 7-day average
SWITCH_MARGIN = 1.10      # switch recipe only when it is over 10% cheaper per point...
SWITCH_MIN_C = 50         # ...and saves at least this much copper for that point at skill 300,
SWITCH_SCALED = True      # scaled down with skill (5c at 30, 25c at 150): cheap low-level crafts still switch


def switch_floor(skill: int) -> float:
    """Copper a point must save before the route leaves its current recipe."""
    return SWITCH_MIN_C * min(skill, 300) / 300.0 if SWITCH_SCALED else SWITCH_MIN_C
CREDIT_PASSES = 3         # route -> material demand -> route, until it settles
SOURCE_LABEL = {"buy": "AH", "vendor": "Vendor", "craft": "Crafted"}


def skill_up_chance(skill: int, learn: int, yellow: int, gray: int) -> float:
    if skill < learn or skill >= gray:
        return 0.0
    if skill < yellow:
        return 1.0
    return (gray - skill) / float(gray - yellow)


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------
def load(conn, house_id: int, profession: str, baseline: str = "realm") -> dict | None:
    prof = conn.execute("SELECT profession_id FROM game.profession WHERE name = %s", (profession,)).fetchone()
    if not prof:
        return None
    recs = []
    for (rid, name, cat, out, ymin, ymax, learn, yellow, gray, is_cd, cost, mats, learned_from) in conn.execute("""
            SELECT r.recipe_id, r.name, r.category, r.output_item_id, r.yield_min, r.yield_max,
                   r.skill_learn, r.skill_yellow, r.skill_gray, r.cooldown OR r.name LIKE 'Transmute%%',
                   c.cost_c, c.mats, coalesce(r.learned_from, 'unknown')
            FROM game.recipe r
            LEFT JOIN calc.craft c ON c.house_id = %s AND c.recipe_id = r.recipe_id
            WHERE r.profession_id = %s AND r.in_forever""", (house_id, prof[0])):
        recs.append({"id": rid, "name": name, "category": cat, "out": out, "yield": (ymin + ymax) / 2.0,
                     "learn": learn, "yellow": yellow, "gray": gray, "cooldown": bool(is_cd), "cost": cost,
                     "mats": (mats or {}).get("reagents") or [], "learned_from": learned_from})

    prefix = PATTERN_PREFIX.get(profession, "Pattern: ")
    patterns = {}
    for iid, pname, vendor_c in conn.execute(
            "SELECT item_id, name, (meta->>'purchase_price_c')::bigint FROM game.item "
            "WHERE class_id = 9 AND name LIKE %s", (prefix + "%",)):
        patterns[pname[len(prefix):].lower()] = {"item_id": iid, "name": pname, "vendor_c": vendor_c}

    ids = ({m["item_id"] for r in recs for m in r["mats"]} | {r["out"] for r in recs if r["out"]}
           | {p["item_id"] for p in patterns.values()})
    ids = list(ids)
    items = {}
    for iid, iname, vsell, binding in conn.execute(
            "SELECT item_id, name, vendor_sell_c, meta->>'binding' FROM game.item WHERE item_id = ANY(%s)", (ids,)):
        items[iid] = {"name": iname, "vendor_sell": vsell or 0, "bop": binding == "ON_ACQUIRE",
                      "market": None, "confidence": 0.0, "troll": False, "avg_qty": 0.0, "listed": 0, "base": None,
                      "latest": None, "avg7": None, "region": None}
    for iid, market, conf, avg_qty, troll, region in conn.execute("""
            SELECT item_id, market_c, confidence, (inputs->>'avg_qty_72h')::numeric,
                   coalesce(inputs->'flags' ? 'far_above_region', false), region_c
            FROM calc.item_value WHERE house_id = %s AND item_id = ANY(%s)""", (house_id, ids)):
        if iid in items:
            items[iid].update(market=market, confidence=float(conf or 0), avg_qty=float(avg_qty or 0),
                              troll=bool(troll), region=region, base=region if baseline == "region" else None)
    for iid, avg7 in conn.execute(
            "SELECT item_id, avg_7d_c FROM calc.item_trend WHERE house_id = %s AND item_id = ANY(%s)",
            (house_id, ids)):
        if iid in items:
            items[iid]["avg7"] = avg7
            if baseline != "region":
                items[iid]["base"] = avg7
    for iid, qty, p5 in conn.execute(
            "SELECT item_id, qty, p5_c FROM market.price_latest WHERE house_id = %s AND item_id = ANY(%s)",
            (house_id, ids)):
        if iid in items:
            items[iid]["listed"] = qty
            items[iid]["latest"] = p5 if qty else None
    snap = conn.execute("SELECT max(seen_at) FROM market.price_latest WHERE house_id = %s AND source = 'blizzard'",
                        (house_id,)).fetchone()[0]
    return {"recipes": recs, "items": items, "patterns": patterns,
            "snapshot_age_min": int((time.time() - snap.timestamp()) // 60) if snap else None}


def data_version(conn) -> str:
    """Changes whenever an import changes recipe data, so cached routes refresh."""
    r = conn.execute("SELECT count(*), coalesce(sum(skill_learn), 0), coalesce(sum(skill_gray), 0), "
                     "count(learn_source), count(*) FILTER (WHERE in_forever) FROM game.recipe").fetchone()
    return ":".join(str(x) for x in r)


def solve(conn, house_id: int, profession: str, start: int, target: int, mode: str = "flat",
          max_overpay_pct: float = 25.0, baseline: str = "realm", rng_buffer_pct: float = 15.0,
          skip: set | None = None) -> dict:
    data = load(conn, house_id, profession, baseline)
    if data is None:
        return {"error": f"Unknown profession {profession}"}
    out = plan(data, start, target, mode=mode, max_overpay_pct=max_overpay_pct, rng_buffer_pct=rng_buffer_pct,
               skip=skip)
    out.update(house_id=house_id, profession=profession, baseline=baseline)
    if out.get("shopping_list"):
        ids = [m["item_id"] for m in out["shopping_list"] if m["source"] == "AH"]
        depth = {iid: (list(p), list(q)) for iid, p, q in conn.execute(
            "SELECT item_id, prices, qtys FROM market.depth_latest WHERE house_id = %s AND item_id = ANY(%s)",
            (house_id, ids))}
        price_now(out, depth)
    return out


def price_now(out: dict, depth: dict) -> dict:
    """Adds what the route costs with its AH materials bought right now (as of the last
    scan): each one bought off the current listings for the whole quantity the route
    needs, cheapest first. Vendor goods, patterns and crafted parts are unchanged.
    A material without enough listed is marked short and the total flagged incomplete."""
    import consumes                                   # web/consumes.py: the same listing walk everywhere
    delta, complete = 0, True
    for m in out["shopping_list"]:
        if m["source"] != "AH":
            m.update(unit_now_c=m["unit_live_c"], subtotal_now_c=m["subtotal_live_c"], short_now=0)
            continue
        w = consumes.walk(*(depth.get(m["item_id"]) or ([], [])), m["qty_needed"])
        m["short_now"] = w["short"]
        m["subtotal_now_c"] = w["cost"]
        m["unit_now_c"] = int(round(w["cost"] / w["filled"])) if w["filled"] else None
        complete &= w["short"] == 0
        delta += w["cost"] - m["subtotal_live_c"] if not w["short"] else 0
    out["total_raw_now_c"] = out["total_raw_c"] + delta
    out["total_now_c"] = out["total_live_c"] + delta
    out["now_complete"] = complete
    return out


# ---------------------------------------------------------------------------
# Planning (pure)
# ---------------------------------------------------------------------------
def usable_price(item: dict | None) -> int | None:
    """An AH price the route may rely on: trustworthy and not a troll listing."""
    if not item or not item["market"] or item["confidence"] < MIN_CONFIDENCE or item["troll"]:
        return None
    return int(item["market"])


def resale(item: dict | None) -> tuple[int, str]:
    """(copper each, how) for selling a crafted item you don't need."""
    if not item:
        return 0, ""
    m = usable_price(item)
    liquid = (m and item["confidence"] >= LIQUID_CONFIDENCE and item["avg_qty"] >= LIQUID_QTY and not item["bop"])
    if liquid and m * (1 - AH_CUT) > item["vendor_sell"]:
        return int(m * (1 - AH_CUT)), "AH"
    return (item["vendor_sell"], "Vendor") if item["vendor_sell"] else (0, "")


def pattern_reference(it: dict | None) -> int | None:
    """The fair price a pattern is judged against: its rolling 7-day average on
    this realm, or, with no history here, the region-wide average."""
    if not it:
        return None
    return it.get("avg7") or it.get("region") or None


def pattern_ah_price(it: dict | None) -> int | None:
    """A pattern's AH price if it can be bought now at a fair price: listed in the
    latest data drop, at most 10% over its reference price (cheaper is fine).
    With neither a 7-day average nor a region average, it doesn't count."""
    ref = pattern_reference(it)
    if not it or not it.get("listed") or not it.get("latest") or not ref:
        return None
    if it["latest"] > ref * (1 + PATTERN_MAX_OVER_7D):
        return None
    return int(it["latest"])


def pattern_source(rec: dict, pat: dict | None, items: dict) -> dict | None:
    """How a recipe is learned and what that costs. None = not obtainable on this
    realm right now (a drop or quest pattern with nothing listed)."""
    it = items.get(pat["item_id"]) if pat else None
    ah_c = pattern_ah_price(it)
    base = lambda c: pattern_reference(it) or c
    src = rec["learned_from"]
    if src == "trainer":
        return {"source": "Trainer", "item_id": None, "name": None, "live_c": 0, "base_c": 0, "price_known": True}
    if src == "vendor":
        vendor_c = pat["vendor_c"] if pat else None
        if ah_c and (not vendor_c or ah_c < vendor_c):
            return {"source": "AH", "item_id": pat["item_id"], "name": pat["name"], "live_c": ah_c,
                    "base_c": base(ah_c), "price_known": True}
        return {"source": "Vendor", "item_id": pat["item_id"] if pat else None,
                "name": pat["name"] if pat else f"Pattern: {rec['name']}", "live_c": vendor_c or 0,
                "base_c": vendor_c or 0, "price_known": bool(vendor_c)}
    if ah_c:
        return {"source": "AH", "item_id": pat["item_id"], "name": pat["name"], "live_c": ah_c,
                "base_c": base(ah_c), "price_known": True}
    if src in ("drop", "quest") or pat:
        return None
    return {"source": "Trainer?", "item_id": None, "name": None, "live_c": 0, "base_c": 0, "price_known": True}


def _prepare(data: dict, start: int, target: int, skip: set):
    items, recs = data["items"], data["recipes"]
    # Who makes what, for crafting materials along the way (never cooldown recipes).
    makers = {}
    for r in recs:
        if (r["out"] and r["cost"] is not None and r["mats"] and not r["cooldown"]
                and not any(m["how"] == "farm" for m in r["mats"])):
            unit = r["cost"] / r["yield"]
            cur = makers.get(r["out"])
            if cur is None or unit < cur["unit"]:
                makers[r["out"]] = {"unit": unit, "learn": r["learn"] if r["learn"] is not None else 0,
                                    "mats": r["mats"], "yield": r["yield"]}
    usable, skipped = [], {"no_skill": 0, "no_price": 0, "drop": [], "cooldown": [], "by_you": []}
    for r in recs:
        if r["id"] in skip:
            skipped["by_you"].append({"recipe_id": r["id"], "name": r["name"]})
            continue
        if r["learn"] is None or r["yellow"] is None or r["gray"] is None:
            skipped["no_skill"] += 1
            continue
        if r["gray"] <= start or r["learn"] >= target:
            continue
        if r["cooldown"]:
            skipped["cooldown"].append(r["name"])
            continue
        if r["cost"] is None or not r["mats"] or any(m["how"] == "farm" for m in r["mats"]):
            skipped["no_price"] += 1            # no price, or needs soulbound mats you farm
            continue
        pat = pattern_source(r, data["patterns"].get(r["name"].lower()), items)
        if pat is None:
            skipped["drop"].append(r["name"])
            continue
        mats = []
        for m in r["mats"]:
            it = items.get(m["item_id"])
            row = {"item_id": m["item_id"], "qty": m["qty"], "how": m["how"], "unit": m["unit_c"],
                   "maker_learn": None, "buy": None}
            if m["how"] == "craft":
                mk = makers.get(m["item_id"])
                row["maker_learn"] = mk["learn"] if mk else 0
                row["buy"] = usable_price(it) if it and it["listed"] > 0 else None
            mats.append(row)
        usable.append({**r, "mats": mats, "pattern": pat})
    return usable, makers, skipped


def craft_at(rec: dict, skill: int):
    """Per-craft cost at this skill and how each material is obtained, or None if
    a material can't be had yet (not craftable at this skill and not buyable)."""
    total, hows = 0.0, []
    for m in rec["mats"]:
        if m["how"] == "craft" and skill < m["maker_learn"]:
            if m["buy"] is None:
                return None
            total += m["buy"] * m["qty"]
            hows.append(("buy", m["buy"]))
        else:
            total += m["unit"] * m["qty"]
            hows.append((m["how"], m["unit"]))
    return total, tuple(hows)


def _route(usable, items, intermediates, start, target, mode, rng_mult, demand):
    """Greedy per-point choice. demand = how many of each crafted material later
    steps use (None = unlimited); credit for a material stops once it's met."""
    produced = defaultdict(float)
    steps, gaps, learned, current = [], [], set(), None
    for s in range(start, target):
        best = cur = None
        for rec in usable:
            p = skill_up_chance(s, rec["learn"], rec["yellow"], rec["gray"])
            if p <= 0:
                continue
            at = craft_at(rec, s)
            if at is None:
                continue
            cost_each, hows = at
            crafts = (1.0 / p) * (1.0 if p >= 0.999 else rng_mult)
            out, made = rec["out"], crafts * rec["yield"]
            useful = 0.0
            if out in intermediates:
                # Worth what the route would otherwise pay for it, for as many as later steps use.
                left = made if demand is None else max(0.0, demand.get(out, 0.0) - produced[out])
                useful = min(made, left)
            credit = intermediates.get(out, 0.0) * useful if out else 0.0
            if mode == "recover" and out:
                credit += resale(items.get(out))[0] * (made - useful)
            cost = cost_each * crafts - credit
            if rec["id"] not in learned and rec["pattern"]["live_c"]:
                cost += rec["pattern"]["live_c"] / max(1, min(target, rec["gray"]) - s)
            oos = any(h == "buy" and (items.get(m["item_id"]) or {}).get("listed", 0) <= 0
                      for (h, _), m in zip(hows, rec["mats"]))
            key = (oos, cost)
            cand = (key, crafts, rec, at)
            if rec is current:
                cur = cand
            if best is None or key < best[0]:
                best = cand
        if best is None:
            gaps.append(s)
            continue
        if (cur is not None and best[2] is not current and cur[0][0] == best[0][0]
                and cur[0][1] <= best[0][1] * SWITCH_MARGIN + switch_floor(s)):
            best = cur
        current = best[2]
        learned.add(current["id"])
        steps.append((s, current, best[1], best[3]))
        if current["out"]:
            produced[current["out"]] += best[1] * current["yield"]
    return steps, gaps


def _demand(steps, intermediates):
    """Crafted materials the route's steps consume, in total."""
    need = defaultdict(float)
    for s, rec, crafts, (cost_each, hows) in steps:
        for (h, _), m in zip(hows, rec["mats"]):
            if m["item_id"] in intermediates:
                need[m["item_id"]] += crafts * m["qty"]
    return dict(need)


def plan(data: dict, start: int, target: int, mode: str = "flat", max_overpay_pct: float = 25.0,
         rng_buffer_pct: float = 15.0, skip: set | None = None) -> dict:
    mode = "recover" if mode in ("recover", "smart") else "flat"
    overpay_mult = 1 + max_overpay_pct / 100.0
    rng_mult = 1 + rng_buffer_pct / 100.0
    items = data["items"]
    usable, makers, skipped = _prepare(data, start, target, set(skip or ()))

    # Route, then what it consumes, then route again with credit capped at that.
    # A material this profession both makes and uses, valued at what the route
    # would otherwise pay for one: the cheaper of buying it and making it.
    reagent_ids = {m["item_id"] for r in usable for m in r["mats"]}
    intermediates = {}
    for iid in reagent_ids & set(makers):
        options = [x for x in (usable_price(items.get(iid)), makers[iid]["unit"]) if x is not None]
        intermediates[iid] = min(options)
    steps, gaps = _route(usable, items, intermediates, start, target, mode, rng_mult, None)
    for _ in range(CREDIT_PASSES - 1):
        demand = _demand(steps, intermediates)
        steps, gaps = _route(usable, items, intermediates, start, target, mode, rng_mult, demand)

    candidates = [(steps, gaps)]
    found = _search_route(usable, items, start, target, rng_mult)
    if found is not None:
        candidates.append(found)
    results = [_finish(st, gp, data, items, makers, skipped, mode, overpay_mult, max_overpay_pct, rng_buffer_pct,
                       start, target) for st, gp in candidates]
    key = "total_live_c" if mode == "recover" else "total_raw_c"
    return min(results, key=lambda r: (r["uncovered_skills"], r[key]))


def _search_route(usable, items, start, target, rng_mult):
    """The cheapest route over whole runs of points: for every recipe and every stretch of
    skill it can cover, the run's crafts plus its pattern (once). Looks ahead where the
    point-by-point route can't (a cheaper recipe that opens later). Crafts needing an
    out-of-stock material are used only when nothing else covers the point.
    Returns (steps, gaps) like _route, or None when some point can't be covered."""
    INF, OOS = float("inf"), 1e12
    n = target - start
    if n <= 0 or not usable:
        return None
    point = []
    for rec in usable:
        row = []
        for e in range(n):
            s = start + e
            p = skill_up_chance(s, rec["learn"], rec["yellow"], rec["gray"])
            at = craft_at(rec, s) if p > 0 else None
            if at is None:
                row.append(None)
                continue
            crafts = (1.0 / p) * (1.0 if p >= 0.999 else rng_mult)
            oos = any(h == "buy" and (items.get(m["item_id"]) or {}).get("listed", 0) <= 0
                      for (h, _), m in zip(at[1], rec["mats"]))
            row.append((crafts * at[0] + (OOS if oos else 0), crafts, at))
        point.append(row)
    best = [INF] * (n + 1)
    how = [None] * (n + 1)
    best[0] = 0.0
    for a in range(n):
        if best[a] == INF:
            continue
        for k, rec in enumerate(usable):
            row = point[k]
            if row[a] is None:
                continue
            # whole crafts: a run makes ceil(its expected crafts), so the part craft is charged too
            run, made = best[a] + (rec["pattern"]["live_c"] or 0), 0.0
            for e in range(a, n):
                if row[e] is None:
                    break
                cost, crafts, at = row[e]
                run += cost
                made += crafts
                total = run + (math.ceil(made - 1e-9) - made) * at[0]
                if total < best[e + 1] - 1e-6:
                    best[e + 1] = total
                    how[e + 1] = (a, k)
    if best[n] == INF:
        return None
    steps, e = [], n
    while e > 0:
        a, k = how[e]
        rec = usable[k]
        for x in range(e - 1, a - 1, -1):
            _, crafts, at = point[k][x]
            steps.append((start + x, rec, crafts, at))
        e = a
    steps.reverse()
    return steps, []


def _finish(steps, gaps, data, items, makers, skipped, mode, overpay_mult, max_overpay_pct, rng_buffer_pct,
            start, target):
    """Price a route: brackets, materials bought vs reused, shopping list, leftovers, totals."""
    # Brackets: consecutive points on one recipe with the same way of getting materials.
    brackets = []
    for s, rec, crafts, (cost_each, hows) in steps:
        b = brackets[-1] if brackets else None
        if b and b["rec"] is rec and b["to"] == s and b["hows"] == hows:
            b["to"], b["raw"] = s + 1, b["raw"] + crafts
        else:
            brackets.append({"rec": rec, "from": s, "to": s + 1, "raw": crafts, "hows": hows, "each": cost_each})

    def name(iid):
        it = items.get(iid)
        return it["name"] if it else f"Item {iid}"

    def base_of(iid, unit, how):
        it = items.get(iid)
        return ((it or {}).get("base") if how == "buy" else unit) or unit

    shop = {}

    def add_to_shop(iid, how, unit, qty, depth=0):
        """Raw materials to buy; a material crafted along the way is broken down."""
        if how == "craft" and iid in makers and depth < 5:
            mk = makers[iid]
            for sm in mk["mats"]:
                add_to_shop(sm["item_id"], sm["how"], sm["unit_c"], qty * sm["qty"] / mk["yield"], depth + 1)
            return
        k = f"i:{iid}"
        if k not in shop:
            b = base_of(iid, unit, how)
            it = items.get(iid) or {}
            shop[k] = {"item_id": iid, "name": name(iid), "source": SOURCE_LABEL.get(how, how), "qty_needed": 0.0,
                       "unit_live_c": int(unit), "unit_base_c": int(b),
                       "max_buy_c": int(round(b * overpay_mult)) if how == "buy" else int(unit),
                       "overpay_pct": round((unit - b) / b * 100, 1) if b else 0.0,
                       "is_spiked": how == "buy" and unit > b * overpay_mult,
                       "avail_qty": it.get("listed", 0) if how == "buy" else None}
        shop[k]["qty_needed"] += qty

    inventory, made_in = defaultdict(float), defaultdict(list)
    out_brackets, paid = [], set()
    total_raw = total_base = 0
    for b in brackets:
        rec, n = b["rec"], max(1, math.ceil(b["raw"] - 1e-9))
        live = base_c = reused = 0.0
        pat, pat_paid = rec["pattern"], 0
        if pat["live_c"] and rec["id"] not in paid:
            paid.add(rec["id"])
            pat_paid = pat["live_c"]
            shop[f"p:{rec['id']}"] = {
                "item_id": pat["item_id"], "name": pat["name"], "source": f"{pat['source']} Pattern", "qty_needed": 1,
                "unit_live_c": pat["live_c"], "unit_base_c": pat["base_c"],
                "max_buy_c": int(round(pat["base_c"] * (1 + PATTERN_MAX_OVER_7D))) if pat["source"] == "AH" else pat["live_c"],
                "overpay_pct": round((pat["live_c"] - pat["base_c"]) / pat["base_c"] * 100, 1) if pat["base_c"] else 0.0,
                "is_spiked": False,     # spiked patterns never make it into a route
                "avail_qty": (items.get(pat["item_id"]) or {}).get("listed") if pat["source"] == "AH" else None}
        mats_out = []
        for (how, unit), m in zip(b["hows"], rec["mats"]):
            need = n * m["qty"]
            use = min(inventory.get(m["item_id"], 0.0), need)
            if use > 1e-9:          # made earlier in this route: already paid for
                inventory[m["item_id"]] -= use
                reused += use * unit
                mats_out.append({"item_id": m["item_id"], "name": name(m["item_id"]), "qty": math.ceil(use - 1e-9),
                                 "source": "From earlier crafts", "unit_live_c": 0})
            rest = need - use
            if rest > 1e-9:
                mats_out.append({"item_id": m["item_id"], "name": name(m["item_id"]), "qty": math.ceil(rest - 1e-9),
                                 "source": SOURCE_LABEL.get(how, how), "unit_live_c": int(unit)})
                add_to_shop(m["item_id"], how, unit, rest)
                live += rest * unit
                base_c += rest * base_of(m["item_id"], unit, how)
        live += pat_paid
        base_c += pat["base_c"] if pat_paid else 0
        live, base_c = int(round(live)), int(round(base_c))
        if rec["out"]:
            inventory[rec["out"]] += n * rec["yield"]
            made_in[rec["out"]].append(len(out_brackets))
        total_raw += live
        total_base += base_c
        out_brackets.append({
            "recipe_id": rec["id"], "item_id": rec["out"] or 0, "output_item_id": rec["out"] or 0,
            "name": rec["name"], "category": rec["category"], "from_skill": b["from"], "to_skill": b["to"],
            "est_crafts": n, "est_raw_c": live, "est_recovery_c": 0, "recovery_tag": "",
            "reused_c": int(round(reused)), "est_live_c": live, "est_base_c": base_c,
            "overpay_pct": round((live - base_c) / base_c * 100, 1) if base_c else 0.0,
            "over_cap": any(how == "buy" and unit > base_of(m["item_id"], unit, how) * overpay_mult
                            for (how, unit), m in zip(b["hows"], rec["mats"])),
            "yield_qty": rec["yield"], "pattern_source": pat["source"], "pattern_name": pat["name"],
            "pattern_item_id": pat["item_id"], "pattern_live_c": pat_paid,
            "pattern_price_c": pat["live_c"], "pattern_price_known": pat["price_known"], "mats": mats_out,
            "skill_colours": {"learn": rec["learn"], "yellow": rec["yellow"], "gray": rec["gray"]},
        })

    # Leftovers. Recover mode credits them to the brackets that made them, latest first.
    leftovers = []
    for iid, qty in inventory.items():
        whole = int(qty + 1e-9)
        if whole <= 0:
            continue
        unit, how = resale(items.get(iid))
        leftovers.append({"item_id": iid, "name": name(iid), "qty": whole, "unit_c": unit, "how": how,
                          "value_c": unit * whole})
        if mode == "recover" and unit:
            left = whole
            for idx in reversed(made_in[iid]):
                ob = out_brackets[idx]
                take = min(left, int(ob["est_crafts"] * ob["yield_qty"] + 1e-9))
                ob["est_recovery_c"] += take * unit
                ob["recovery_tag"] = how
                left -= take
                if left <= 0:
                    break
    total_live = 0
    for ob in out_brackets:
        ob["est_live_c"] = ob["est_raw_c"] - ob["est_recovery_c"]
        total_live += ob["est_live_c"]
    leftovers.sort(key=lambda x: -x["value_c"])

    shopping = sorted(shop.values(), key=lambda x: (0 if "Pattern" in x["source"] else 1,
                                                    -(x["unit_live_c"] * x["qty_needed"])))
    for m in shopping:
        m["qty_needed"] = math.ceil(m["qty_needed"] - 1e-9)
        m["subtotal_live_c"] = m["unit_live_c"] * m["qty_needed"]
        m["low_stock"] = m["avail_qty"] is not None and 0 < m["avail_qty"] < m["qty_needed"]

    warnings = _warnings(mode, gaps, out_brackets, skipped, leftovers, shopping, data["snapshot_age_min"],
                         total_raw, total_base, max_overpay_pct)
    recovered = total_raw - total_live if mode == "recover" else 0
    return {
        "mode": mode, "start_skill": start, "target_skill": target, "max_overpay_pct": max_overpay_pct,
        "rng_buffer_pct": rng_buffer_pct, "snapshot_age_min": data["snapshot_age_min"],
        "total_live_c": total_live, "total_raw_c": total_raw, "total_base_c": total_base,
        "total_recovery_c": recovered,
        "recovery_pct": round(recovered / total_raw * 100, 1) if total_raw else 0.0,
        "roi_pct": round((recovered - total_raw) / total_raw * 100, 1) if total_raw else 0.0,
        "route_overpay_pct": round((total_raw - total_base) / total_base * 100, 1) if total_base else 0.0,
        "warnings": warnings, "brackets": out_brackets, "shopping_list": shopping,
        "uncovered_skills": len(gaps), "excluded_cooldowns": sorted(set(skipped["cooldown"])), "leftovers": leftovers,
        "skipped_by_you": sorted(skipped["by_you"], key=lambda x: x["name"]),
    }


def _warnings(mode, gaps, brackets, skipped, leftovers, shopping, age, total_raw, total_base, max_overpay_pct):
    w = []

    def add(code, severity, message):
        w.append({"code": code, "severity": severity, "message": message})

    if gaps:
        add("ROUTE_GAP", "danger", f"No usable recipe for {len(gaps)} skill point(s), first at {gaps[0]}. "
                                   "The route is incomplete there.")
    if any(b["pattern_source"] == "Trainer?" for b in brackets):
        add("TRAINER_ASSUMED", "info", "Steps marked 'Trainer?' aren't on the wiki, so we assume your trainer "
                                       "teaches them.")
    if any(b["pattern_source"] == "Vendor" for b in brackets):
        unknown = [b["name"] for b in brackets if b["pattern_source"] == "Vendor" and not b["pattern_price_known"]]
        add("VENDOR_PATTERNS", "info", "Priced at Blizzard's listed vendor price. Some need reputation or are "
                                       "limited stock: use Skip if you can't get one."
            + (f" Price unknown for: {', '.join(sorted(set(unknown))[:3])}." if unknown else ""))
    add("DATA_SOURCES", "info", "Skill colours from the WoW: Forever client; learn levels and pattern "
                                "sources from Warcraft Wiki (CC BY-SA 4.0). Training fees not included yet.")
    if skipped["by_you"]:
        add("SKIPPED_BY_YOU", "info", f"{len(skipped['by_you'])} recipe(s) you skipped are left out of this route.")
    if skipped["drop"]:
        add("DROP_PATTERNS_SKIPPED", "info", f"{len(skipped['drop'])} recipes left out: their drop or quest pattern "
                                             "isn't on the AH right now at a fair price.")
    if skipped["cooldown"]:
        add("COOLDOWNS_EXCLUDED", "info",
            "Left out (" + ", ".join(sorted(set(skipped["cooldown"]))[:4]) + ").")
    if skipped["no_skill"] or skipped["no_price"]:
        add("RECIPES_SKIPPED", "info", f"{skipped['no_skill']} with no skill data, "
                                       f"{skipped['no_price']} with a material that has no usable price here.")
    if any(m["source"] == "Vendor" for m in shopping):
        add("VENDOR_MATS", "info", "Thread, dye, vials, flux and other vendor goods are bought from a vendor at "
                                   "Blizzard's listed price (unconfirmed in game) when that beats the AH.")
    if any(b["reused_c"] for b in brackets):
        add("REUSED_CRAFTS", "info", "Things you craft along the way (bolts, bars, leather) are used in later "
                                     "steps, not bought again.")
    if leftovers:
        top = ", ".join(f"{l['qty']}x {l['name']}" for l in leftovers[:3])
        worth = sum(l["value_c"] for l in leftovers)
        add("LEFTOVERS", "info", f"You'll end with {top}" + (" and more" if len(leftovers) > 3 else "")
            + f", worth about {worth // 10000}g {worth // 100 % 100}s"
            + (" (already credited)." if mode == "recover" else " if sold (not taken off the total)."))
    if mode == "recover":
        add("RECOVER_RULES", "info", "Leftovers are credited at AH price only for busy, steady markets; "
                                     "everything else at vendor price.")
    if age is None or age > 75:
        add("STALE_SYNC", "warning", "No recent AH snapshot for this realm." if age is None
            else f"Prices for this realm are {age} min old.")
    over = round((total_raw - total_base) / total_base * 100, 1) if total_base else 0.0
    if over > max_overpay_pct:
        spiked = [m["name"] for m in shopping if m["is_spiked"]][:3]
        add("PRICE_SPIKE", "danger", f"Route is +{over}% above its price baseline"
            + (f" (driven by {', '.join(spiked)})" if spiked else "") + ".")
    oos = [m["name"] for m in shopping if m["avail_qty"] == 0]
    if oos:
        add("OUT_OF_STOCK", "danger", "Nothing listed right now: " + ", ".join(oos[:4]))
    low = [f"{m['name']} (need {m['qty_needed']}, {m['avail_qty']} listed)" for m in shopping if m["low_stock"]]
    if low:
        add("LOW_STOCK", "info", "" + "; ".join(low[:4]))
    return w
