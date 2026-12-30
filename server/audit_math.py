#!/usr/bin/env python3
"""ForeverTicker math check: recomputes the site's numbers a second, independent way and
reports every place the two disagree. Read-only: one REPEATABLE READ, READ ONLY transaction,
so the engine running at the same time can't make the two sides look different.

    sudo -u ftweb python3 /opt/foreverticker/src/server/audit_math.py            # all checks, house 113 leveling
    sudo -u ftweb python3 /opt/foreverticker/src/server/audit_math.py --houses all

What is checked, and against what
  1. Market value (calc.item_value.market_c): re-taken from market.price_hourly with the
     documented rule (median of hourly p5 over 72h, 7 days if seen in fewer than 6 hours),
     at the moment the engine computed it. Sampled.
  2. Craft costs and profits (calc.craft): every recipe on every house, recomputed from the
     same inputs (usable market values, vendor staples, recipes) with a separate solver that
     keeps going until nothing gets cheaper, then cost, value, profit after the AH cut and
     break-even re-derived.
  3. Leveling (web/leveling.py plan()): for each profession, the cheapest route found by an
     exhaustive search over the same recipes and skill-up odds (every recipe run of every
     length, pattern paid once per run) is compared with what our route actually costs.
     The search ignores materials reused from earlier crafts, so its total can only be too
     high: if it still beats our route, a cheaper route really exists.
"""
from __future__ import annotations

import argparse
import math
import os
import random
import sys
from collections import defaultdict
from datetime import timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
WEB = os.environ.get("FT_WEB_DIR") or os.path.join(HERE, "..", "web")
sys.path.insert(0, WEB)

DSN = os.environ.get("FT_DSN", "dbname=forever")
MIN_CONFIDENCE = 0.3
LEVEL_PROFS = ("Alchemy", "Blacksmithing", "Cooking", "Enchanting", "Engineering", "First Aid",
               "Leatherworking", "Tailoring")
OOS_PENALTY = 1e12          # a point that needs an out-of-stock material: only if nothing else works


# ---------------------------------------------------------------------------
# Pure parts (tested in tests/test_audit_math.py)
# ---------------------------------------------------------------------------
def median_disc(values):
    """PostgreSQL percentile_disc(0.5): the first value whose share reaches half (lower median)."""
    v = sorted(values)
    return v[max(0, math.ceil(0.5 * len(v)) - 1)] if v else None


def market_value(hours, at):
    """hours = [(hour datetime, p5)], at = when it was computed -> (value, window)."""
    h7 = [(h, p) for h, p in hours if at - timedelta(days=7) < h <= at]
    h72 = [p for h, p in h7 if h > at - timedelta(hours=72)]
    if len(h72) >= 6:
        return median_disc(h72), "72h"
    return (median_disc([p for _, p in h7]), "7d") if h7 else (None, None)


def cheapest_units(buy, vendor, recipes):
    """Cheapest unit cost of every item for one profession, solved to the end.
    buy {item: copper}, vendor {item: copper} (always used when sold by a vendor),
    recipes [(output, avg_yield, [(item, qty)])] that may be crafted along the way.
    Returns {item: (unit cost, 'buy'|'vendor'|'craft')}."""
    best = {i: (float(c), "buy") for i, c in buy.items()}
    best.update({i: (float(c), "vendor") for i, c in vendor.items()})
    for _ in range(100):                      # far more passes than any real chain needs
        changed = False
        for out, y, parts in recipes:
            if not out or not parts or any(i not in best for i, _ in parts):
                continue
            unit = sum(best[i][0] * q for i, q in parts) / y
            if out not in best or unit < best[out][0] - 1e-9:
                best[out] = (unit, "craft")
                changed = True
        if not changed:
            break
    return best


def craft_numbers(parts, units, soulbound, out, avg_yield, out_market, cut):
    """(cost, value, profit, break_even) for one recipe, or None when it can't be priced."""
    missing = {i for i, _ in parts if i not in units}
    if not parts or (missing - soulbound) or len(missing) == len(parts):
        return None
    cost = math.ceil(sum(units[i][0] * q for i, q in parts if i not in missing))
    value = profit = None
    if out and out_market is not None:
        value = round(out_market * avg_yield)
        profit = math.floor(value * (1 - cut)) - cost
    be = math.ceil(cost / avg_yield / (1 - cut)) if out else None
    return cost, value, profit, be


def chance(skill, learn, yellow, gray):
    if skill < learn or skill >= gray:
        return 0.0
    if skill < yellow:
        return 1.0
    return (gray - skill) / float(gray - yellow)


def per_craft(rec, skill):
    """Cost of one craft at this skill, and whether it needs an out-of-stock material."""
    total, oos = 0.0, False
    for m in rec["mats"]:
        if m["how"] == "craft" and skill < m["maker_learn"]:
            if m["buy"] is None:
                return None
            total += m["buy"] * m["qty"]
            oos |= not m.get("listed", 1)
        else:
            total += m["unit"] * m["qty"]
            oos |= m["how"] == "buy" and not m.get("listed", 1)
    return total, oos


def cheapest_route(recs, start, target, rng_mult):
    """Exhaustive search: best[s] = cheapest way to reach skill s, trying every recipe for
    every run of points [s, e). Pattern charged once per run. Returns (cost, runs)."""
    INF = float("inf")
    n = target - start
    point, each = {}, {}                      # recipe -> cost of each point (INF where it can't help), crafts, cost a craft
    for r in recs:
        row, ce = [], []
        for e in range(n):
            s = start + e
            p = chance(s, r["learn"], r["yellow"], r["gray"])
            pc = per_craft(r, s) if p > 0 else None
            if pc is None:
                row.append(INF)
                ce.append((0.0, 0.0))
                continue
            crafts = (1.0 / p) * (1.0 if p >= 0.999 else rng_mult)
            row.append(crafts * pc[0] + (OOS_PENALTY if pc[1] else 0))
            ce.append((crafts, pc[0]))
        point[r["id"]], each[r["id"]] = row, ce
    best = [INF] * (n + 1)
    how = [None] * (n + 1)
    best[0] = 0.0
    for a in range(n):
        if best[a] == INF:
            continue
        for r in recs:
            row, ce = point[r["id"]], each[r["id"]]
            if row[a] == INF:
                continue
            # crafts come whole: a run of points makes ceil(its expected crafts)
            run, made = best[a] + (r["pattern_c"] or 0), 0.0
            for e in range(a, n):
                c = row[e]
                if c == INF:
                    break
                run += c
                made += ce[e][0]
                total = run + (math.ceil(made - 1e-9) - made) * ce[e][1]
                if total < best[e + 1] - 1e-6:
                    best[e + 1] = total
                    how[e + 1] = (a, r["id"])
    runs, e = [], n
    while e > 0 and how[e]:
        a, rid = how[e]
        runs.append((start + a, start + e, rid))
        e = a
    return best[n], list(reversed(runs))


# ---------------------------------------------------------------------------
# Database checks
# ---------------------------------------------------------------------------
def check_market(conn, sample):
    rows = conn.execute("SELECT house_id, item_id, market_c, computed_at FROM calc.item_value "
                        "WHERE market_c IS NOT NULL").fetchall()
    random.seed(7)
    picks = random.sample(rows, min(sample, len(rows)))
    bad, timing = [], []
    for h, i, m, at in picks:
        hours = conn.execute("SELECT hour, p5_c FROM market.price_hourly WHERE house_id = %s AND item_id = %s "
                             "AND hour > %s - INTERVAL '7 days' AND hour <= %s", (h, i, at, at)).fetchall()
        v, w = market_value(hours, at)
        if v is not None and int(v) == int(m):
            continue
        # The collector keeps updating the current hour's price after the engine has run, so a
        # value worked out from that hour as it is now can differ. Without it, does it match?
        newest = max((x for x, _ in hours), default=None)
        v2, _ = market_value([(x, p) for x, p in hours if x != newest], at)
        (timing if v2 is not None and abs(int(v2) - int(m)) <= abs(int(v or 0) - int(m)) else bad).append((h, i, m, v, w))
    print(f"\n1. MARKET VALUE  {len(picks)} sampled, {len(picks) - len(bad) - len(timing)} match, "
          f"{len(timing)} differ only by the hour still being updated, {len(bad)} differ")
    for h, i, m, v, w in bad[:10]:
        print(f"   house {h} item {i}: site {m}c, check {v}c ({w})")
    return len(bad)


def check_crafts(conn):
    cut = float(conn.execute("SELECT cut_pct FROM game.ah_rule WHERE duration_h = 24").fetchone()[0])
    recipes, prof_of, cd = {}, {}, set()
    for rid, out, lo, hi, prof, is_cd in conn.execute(
            "SELECT recipe_id, output_item_id, yield_min, yield_max, profession_id, "
            "cooldown OR name LIKE 'Transmute%%' FROM game.recipe WHERE in_forever"):
        recipes[rid] = (out, (lo + hi) / 2.0)
        prof_of[rid] = prof
        if is_cd:
            cd.add(rid)
    parts = defaultdict(list)
    for rid, iid, q in conn.execute("SELECT recipe_id, item_id, qty FROM game.recipe_reagent"):
        if rid in recipes:
            parts[rid].append((iid, q))
    vendor = dict(conn.execute("SELECT item_id, price_c FROM game.vendor_item WHERE NOT limited").fetchall())
    soulbound = {i for (i,) in conn.execute("SELECT item_id FROM game.item WHERE meta->>'binding' = 'ON_ACQUIRE'")}
    market = defaultdict(dict)
    for h, i, m in conn.execute(
            "SELECT house_id, item_id, market_c FROM calc.item_value WHERE market_c IS NOT NULL "
            "AND confidence >= %s AND NOT coalesce(inputs->'flags' ? 'far_above_region', false)", (MIN_CONFIDENCE,)):
        market[h][i] = int(m)
    site = {(h, r): (c, v, p, b) for h, r, c, v, p, b in conn.execute(
        "SELECT house_id, recipe_id, cost_c, value_c, profit_c, break_even_c FROM calc.craft")}
    by_prof = defaultdict(list)
    for rid, p in prof_of.items():
        by_prof[p].append(rid)

    checked, diffs, missing_site, extra_site, cheaper_ah = 0, [], 0, 0, 0
    for h, prices in market.items():
        for prof, rids in by_prof.items():
            chain = [(recipes[r][0], recipes[r][1], parts[r]) for r in rids if r not in cd and recipes[r][0]]
            units = cheapest_units(prices, vendor, chain)
            for rid in rids:
                out, y = recipes[rid]
                mine = craft_numbers(parts[rid], units, soulbound, out, y, prices.get(out), cut)
                theirs = site.get((h, rid))
                if mine is None and theirs is None:
                    continue
                checked += 1
                if theirs is None:
                    missing_site += 1
                    continue
                if mine is None:
                    extra_site += 1
                    continue
                if any(a != b for a, b in zip(mine, theirs)):
                    diffs.append((abs((theirs[0] or 0) - mine[0]), h, rid, theirs, mine))
        cheaper_ah += sum(1 for i, c in vendor.items() if i in prices and prices[i] < c * 0.9)
    print(f"\n2. CRAFTS  AH cut {cut:.0%}  {checked:,} checked, {checked - len(diffs) - missing_site - extra_site:,} match, "
          f"{len(diffs):,} differ, {missing_site:,} missing on site, {extra_site:,} on site but unpriceable here")
    for _, h, rid, t, m in sorted(diffs, reverse=True)[:12]:
        print(f"   house {h} recipe {rid}: site cost/value/profit/break-even {t}  check {m}")
    print(f"   (info) vendor staples listed on the AH over 10% below the vendor price, summed over houses: {cheaper_ah:,}")
    return len(diffs) + missing_site + extra_site


def route_gap(data, start=1, target=300, rng_mult=1.15):
    """Our flat route vs the exhaustive search, on the planner's own inputs.
    Returns (ours paid, cheapest found, uncovered points, runs, names)."""
    import leveling as L
    ours = L.plan(data, start, target, mode="flat", rng_buffer_pct=(rng_mult - 1) * 100)
    usable, _, _ = L._prepare(data, start, target, set())
    recs = []
    for r in usable:
        mats = []
        for m in r["mats"]:
            it = data["items"].get(m["item_id"]) or {}
            mats.append({**m, "listed": it.get("listed", 0) if m["how"] == "buy" else 1})
        recs.append({"id": r["id"], "learn": r["learn"], "yellow": r["yellow"], "gray": r["gray"],
                     "mats": mats, "pattern_c": r["pattern"]["live_c"] or 0, "name": r["name"]})
    best, runs = cheapest_route(recs, start, target, rng_mult)
    return ours["total_raw_c"], best, ours["uncovered_skills"], runs, {r["id"]: r["name"] for r in recs}


# name -> (margin, copper floor at skill 300, scaled with skill)
VARIANTS = {"old 50c": (1.10, 50, False), "scaled": (1.10, 50, True), "5% scaled": (1.05, 50, True),
            "no rule": (1.0, 0, False)}


def switch_variant(data, margin, floor_c, scaled, start=1, target=300):
    """Our planner's route total with a different recipe-switch rule."""
    import leveling as L
    keep = (L.SWITCH_MARGIN, L.SWITCH_MIN_C, L.SWITCH_SCALED)
    L.SWITCH_MARGIN, L.SWITCH_MIN_C, L.SWITCH_SCALED = margin, floor_c, scaled
    try:
        return L.plan(data, start, target, mode="flat")["total_raw_c"]
    finally:
        L.SWITCH_MARGIN, L.SWITCH_MIN_C, L.SWITCH_SCALED = keep


LEGACY_STEPS = ((1, 150), (150, 225), (225, 300))


def slice_cost(plan, lo, hi):
    """What the [lo, hi) part of a planned route costs: its brackets inside the range, and a
    bracket that straddles an edge counted by the share of its points inside."""
    total = 0.0
    for b in plan["brackets"]:
        a, z = b["from_skill"], b["to_skill"]
        inside = max(0, min(z, hi) - max(a, lo))
        if inside:
            total += b["est_raw_c"] * inside / (z - a)
    return total


def legacy_gaps(data):
    """For each Legacy step: (step, the full 1-300 route's cost over it, a route planned for it)."""
    import leveling as L
    full = L.plan(data, 1, 300, mode="flat")
    out = []
    for lo, hi in LEGACY_STEPS:
        own = L.plan(data, lo, hi, mode="flat")
        if own["uncovered_skills"]:
            continue
        out.append(((lo, hi), slice_cost(full, lo, hi), own["total_raw_c"]))
    return full["total_raw_c"], out


def check_legacy(conn, houses):
    import leveling as L
    rows, worst = [], []
    for h in houses:
        for prof in LEVEL_PROFS:
            data = L.load(conn, h, prof)
            if not data or not data["recipes"]:
                continue
            full, steps = legacy_gaps(data)
            rows.append((h, prof, full, steps))
            for (lo, hi), part, own in steps:
                if part - own > max(50, part * 0.02):
                    worst.append(((part - own) / part, h, prof, lo, hi, part, own))
    print(f"\n4. LEGACY STEPS  stopping at 150 / 225 / 300: the 1-300 route's slice vs a route planned for that step")
    print(f"   {len(worst)} steps where planning for the step saves over 2% and 50c")
    for pct, h, prof, lo, hi, part, own in sorted(worst, reverse=True)[:15]:
        print(f"   house {h} {prof} {lo}-{hi}: slice {part / 10000:.2f}g, planned for it {own / 10000:.2f}g "
              f"({pct:.0%} less, saves {(part - own) / 10000:.2f}g)")
    print("\n   " + f"{'house':>6} {'profession':<15}{'1-300':>10}" + "".join(f"{f'{lo}-{hi}':>16}" for lo, hi in LEGACY_STEPS)
          + f"{'3 steps':>10}")
    for h, prof, full, steps in rows:
        cells = {st: (part, own) for st, part, own in steps}
        line = f"{h:>6} {prof:<15}{full / 10000:>10.2f}"
        for st in LEGACY_STEPS:
            line += f"{cells[st][0] / 10000:>8.2f}/{cells[st][1] / 10000:<7.2f}" if st in cells else f"{'-':>16}"
        chain = sum(c[1] for c in cells.values()) if len(cells) == len(LEGACY_STEPS) else None
        line += f"{chain / 10000:>10.2f}" if chain is not None else f"{'-':>10}"
        print("   " + line)
    print("   (each step: slice of the 1-300 route / route planned for that step; '3 steps' = the three planned steps chained)")
    return 0                                   # a comparison, not an error


def de_compare(events, model_bands):
    """Players' real disenchants vs the tables. events: [(kind, ilvl, [(mat, qty), ...])];
    model_bands(kind, ilvl) -> (lo, hi, [(mat, prob, qmin, qmax)]) or None.
    Returns {(kind, lo, hi): {"n": events, "mats": {mat: (seen share, avg qty when seen,
    model prob, model avg qty)}}}: a material the tables don't list has model prob 0."""
    out = {}
    for kind, ilvl, results in events:
        band = model_bands(kind, ilvl)
        if not band:
            continue
        lo, hi, outs = band
        b = out.setdefault((kind, lo, hi), {"n": 0, "seen": defaultdict(int), "qty": defaultdict(int), "outs": outs})
        b["n"] += 1
        for mat, qty in results:
            b["seen"][mat] += 1
            b["qty"][mat] += qty
    final = {"_salvager": salvager_estimate(events, model_bands)}
    for key, b in out.items():
        mats = {}
        model = {m: (p, (q1 + q2) / 2.0) for m, p, q1, q2 in b["outs"]}
        for mat in set(b["seen"]) | set(model):
            n = b["seen"].get(mat, 0)
            mats[mat] = (n / b["n"], (b["qty"][mat] / n) if n else 0.0, *model.get(mat, (0.0, 0.0)))
        final[key] = {"n": b["n"], "mats": mats}
    return final


def salvager_estimate(events, model_bands, mats=None):
    """With the Arcane Salvager on: how much more dust and essence than the base tables, and how
    often a disenchant gave more than the table's maximum (a sure sign of a proc; a lower bound,
    since a proc from 1 to 2 still looks normal). Per material seen: compared with the table's
    average quantity for that material in that band.
    Returns {"events", "units", "base_units", "bonus", "over_max", "over_share", "hist": {qty: count}}."""
    import disenchant as D
    mats = mats or D.SALVAGER_IDS
    n = units = base = over = 0
    hist = defaultdict(int)
    for kind, ilvl, results in events:
        band = model_bands(kind, ilvl)
        if not band:
            continue
        table = {m: (q1, q2) for m, _p, q1, q2 in band[2]}
        for mat, qty in results:
            if mat not in mats or mat not in table:
                continue
            q1, q2 = table[mat]
            n += 1
            units += qty
            base += (q1 + q2) / 2.0
            over += qty > q2
            hist[qty] += 1
    return {"events": n, "units": units, "base_units": base, "bonus": (units / base - 1) if base else None,
            "over_max": over, "over_share": (over / n) if n else None, "hist": dict(hist)}


def check_disenchant(conn):
    import disenchant as D
    try:
        rows = conn.execute(
            "SELECT d.src_item_id, d.results, i.item_level, i.quality, i.class_id, i.meta, d.camp "
            "FROM crowd.disenchant d JOIN game.item i ON i.item_id = d.src_item_id").fetchall()
    except Exception:                                   # before migration 012: no camp column yet
        conn.rollback()
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        rows = [r + (None,) for r in conn.execute(
            "SELECT d.src_item_id, d.results, i.item_level, i.quality, i.class_id, i.meta "
            "FROM crowd.disenchant d JOIN game.item i ON i.item_id = d.src_item_id").fetchall()]
    names = dict(conn.execute("SELECT item_id, name FROM game.item WHERE item_id = ANY(%s)",
                              (list(D.ALL_MAT_IDS) + [m for r in rows for m, _ in r[1]],)).fetchall())
    groups = {0: [], 1: [], 2: [], None: []}
    unclassified = 0
    for src, results, ilvl, q, cls, meta, camp in rows:
        kind, _ = D.classify({"item_level": ilvl, "quality": q, "class_id": cls, "meta": meta})
        if not kind:
            unclassified += 1
            continue
        groups[camp if camp in groups else None].append((kind, int(ilvl), [(int(m), int(n)) for m, n in results]))
    print(f"\n5. DISENCHANT  {len(rows)} real disenchants from players"
          f"{f' ({unclassified} not matched to a table row)' if unclassified else ''}:  "
          f"{len(groups[0])} without the Arcane Salvager, {len(groups[1])} with it, {len(groups[2])} unsure, "
          f"{len(groups[None])} from addons too old to say")
    for label, evs in (("WITH the Salvager", groups[1]), ("addons too old to say (assume with if you know they were)", groups[None])):
        sv = salvager_estimate(evs, D.find_band)
        if sv["events"]:
            print(f"   Salvager, {label}: dust and essence {sv['units']} made vs {sv['base_units']:.1f} on the base tables "
                  f"= {sv['bonus']:+.0%}; over the table's max {sv['over_max']} of {sv['events']} ({sv['over_share']:.0%}); "
                  "quantities " + ", ".join(f"{q}x{c}" for q, c in sorted(sv["hist"].items())))
    for label, evs in (("WITHOUT the Salvager: the base tables", groups[0]), ("addons too old to say", groups[None])):
        comp = de_compare(evs, D.find_band)
        comp.pop("_salvager", None)
        if not comp:
            continue
        print(f"   {label}, per band: material  seen (tables)  avg qty when seen (tables)   * = differs a lot")
        for (kind, lo, hi), b in sorted(comp.items()):
            print(f"   {D.KIND_LABELS[kind]} item level {lo}-{hi}: {b['n']} disenchants")
            for mat, (seen, qty, prob, mq) in sorted(b["mats"].items(), key=lambda x: -max(x[1][0], x[1][2])):
                flag = "*" if (b["n"] >= 10 and (abs(seen - prob) > 0.15 or (seen and prob and abs(qty - mq) > 0.75))) \
                    or (seen and not prob) else " "
                print(f"    {flag} {names.get(mat, mat)!s:<26} {seen:>5.0%} ({prob:>4.0%})   {qty:>4.2f} ({mq:.2f})")
    return 0


def check_leveling(conn, houses):
    import leveling as L
    worst, total, found, variants = [], 0, 0, []
    for h in houses:
        for prof in LEVEL_PROFS:
            data = L.load(conn, h, prof)
            if not data or not data["recipes"]:
                continue
            paid, best, uncovered, runs, names = route_gap(data)
            total += 1
            variants.append((h, prof, best, {k: switch_variant(data, *v) for k, v in VARIANTS.items()}))
            if best >= OOS_PENALTY or uncovered:
                state = ("also stuck" if best == float("inf") else
                         "found a way" if best < OOS_PENALTY else "needs out-of-stock items")
                print(f"   house {h} {prof}: {uncovered} points our route can't cover; search {state}")
                continue
            gap = paid - best
            if gap > max(50, paid * 0.02):
                found += 1
                worst.append((gap / paid if paid else 0, h, prof, paid, best,
                              ", ".join(f"{a}-{b} {names[rid]}" for a, b, rid in runs)))
    print(f"\n3. LEVELING 1-300 (flat)  {total} routes checked, {found} where a cheaper route exists (by over 2% and 50c)")
    for pct, h, prof, paid, best, runs in sorted(worst, reverse=True)[:10]:
        print(f"   house {h} {prof}: ours {paid / 10000:.2f}g, cheaper {best / 10000:.2f}g ({pct:.0%} less)")
        print(f"      via {runs[:400]}")
    print("\n   Recipe-switch rule compared (route total in gold; search = cheapest found, without reuse credit):")
    print("   " + f"{'house':>6} {'profession':<15}" + "".join(f"{k:>11}" for k in VARIANTS) + f"{'search':>11}")
    for h, prof, best, v in variants:
        print("   " + f"{h:>6} {prof:<15}" + "".join(f"{v[k] / 10000:>11.2f}" for k in VARIANTS)
              + (f"{best / 10000:>11.2f}" if best < OOS_PENALTY else f"{'-':>11}"))
    return found


def main() -> int:
    import psycopg
    ap = argparse.ArgumentParser()
    ap.add_argument("--houses", default="113", help="houses for the leveling check: 'all' or 113,114,...")
    ap.add_argument("--sample", type=int, default=400, help="market values to re-check")
    ap.add_argument("--skip", default="", help="comma list of checks to skip: market,crafts,leveling,legacy,disenchant")
    a = ap.parse_args()
    skip = set(filter(None, a.skip.split(",")))
    with psycopg.connect(DSN) as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
        houses = ([h for (h,) in conn.execute("SELECT house_id FROM game.house ORDER BY 1")]
                  if a.houses == "all" else [int(x) for x in a.houses.split(",")])
        problems = 0
        if "market" not in skip:
            problems += check_market(conn, a.sample)
        if "crafts" not in skip:
            problems += check_crafts(conn)
        if "leveling" not in skip:
            problems += check_leveling(conn, houses)
        if "legacy" not in skip:
            check_legacy(conn, houses)
        if "disenchant" not in skip:
            check_disenchant(conn)
        conn.rollback()
    print(f"\n{'ALL CHECKS MATCH' if problems == 0 else f'{problems} things to look at'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
