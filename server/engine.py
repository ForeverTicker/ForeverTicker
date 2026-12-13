#!/usr/bin/env python3
"""ForeverTicker pricing engine: market value, trends, craft costs.

Runs after the collector. Reads market.price_hourly / market.price_daily and
rewrites two tables:

  calc.item_value  market value per item per house, the region value, a
                   confidence score and an "inputs" panel that shows the math
  calc.item_trend  last price, 24h / 7d / 30d change, highs, lows, averages,
                   volatility

Rules, so every number can be explained:
  * Price used everywhere is the hourly 5th-percentile unit price (p5): what
    you would actually pay for a normal amount, not one lone cheap listing.
  * Market value = median of the hourly p5 over the last 72 hours. If the item
    was seen in fewer than 6 of those hours, the median over 7 days is used.
  * Troll hours: an hour whose p5 is more than 10x the item's own 7-day median
    is left out of highs, lows and averages (it is still stored in history).
    For 30-day and 1-year highs/lows, a day whose high is over 10x (or low is
    under 1/10 of) the median daily close counts at its close instead.
  * Flags (shown, never hidden): far_above_region (market value more than 20x
    the median of the region's other houses, with 3+ houses to compare) and
    lone_listing (fewer than 2 units listed on average).
  * Confidence 0..1 = share of the 72 hours with data, x0.2 if far_above_region,
    x0.7 if lone_listing.
  * Sales are measured, not guessed, from listings followed between snapshots
    (market.sale_daily, written by the collector). A listing that vanishes with
    time left counts as bought; cancellations look the same, so sales read a
    little high. One that vanishes in its last 30 minutes counts as expired.
      sold_per_day = units bought over the last 7 days / days tracked (NULL
                     until the house has been tracked a full day)
      sell_through = share of near-market listings (within 10% of the cheap
                     end when posted) that sold, last 7 days; NULL until 10
                     such listings have finished
      sold_7d      = units bought in the last 7 days, once 7 days are tracked
    A change that cannot be measured (for example 7d before we have 7 days) is
    NULL, not an estimate.
"""
import os
import sys
import time
from datetime import datetime, timezone

import psycopg

DSN = os.environ.get("FT_DSN", "dbname=forever")


def log(msg: str) -> None:
    print(f"{datetime.now(timezone.utc):%Y-%m-%dT%H:%M:%SZ} {msg}", flush=True)


VALUE_SQL = """
WITH h7 AS (
    SELECT house_id, item_id, hour, p5_c, qty
    FROM market.price_hourly
    WHERE hour > now() - INTERVAL '7 days'
),
s AS (
    SELECT house_id, item_id,
           percentile_disc(0.5) WITHIN GROUP (ORDER BY p5_c)
               FILTER (WHERE hour > now() - INTERVAL '72 hours') AS med72,
           count(*) FILTER (WHERE hour > now() - INTERVAL '72 hours')  AS n72,
           percentile_disc(0.5) WITHIN GROUP (ORDER BY p5_c)           AS med7d,
           count(*)                                                   AS n7d,
           avg(qty) FILTER (WHERE hour > now() - INTERVAL '72 hours')   AS avg_qty72,
           max(hour)                                                  AS last_hour
    FROM h7 GROUP BY house_id, item_id
),
v AS (
    SELECT s.*,
           CASE WHEN n72 >= 6 THEN med72 ELSE med7d END AS market_c,
           CASE WHEN n72 >= 6 THEN '72h' ELSE '7d' END  AS window_used
    FROM s
)
INSERT INTO calc.item_value (house_id, item_id, market_c, region_c, sold_per_day, sell_through,
                             confidence, sample_size, computed_at, inputs)
SELECT house_id, item_id, market_c, NULL, NULL, NULL,
       least(1.0, n72 / 72.0) * CASE WHEN coalesce(avg_qty72, 0) < 2 THEN 0.7 ELSE 1 END,
       CASE WHEN window_used = '72h' THEN n72 ELSE n7d END,
       now(),
       jsonb_build_object('method', 'median of hourly p5', 'window', window_used,
                          'hours_with_data_72h', n72, 'hours_with_data_7d', n7d,
                          'avg_qty_72h', round(coalesce(avg_qty72, 0)::numeric, 1),
                          'last_seen', last_hour,
                          'flags', CASE WHEN coalesce(avg_qty72, 0) < 2
                                        THEN jsonb_build_array('lone_listing') ELSE '[]'::jsonb END)
FROM v
ON CONFLICT (house_id, item_id) DO UPDATE SET
    market_c = EXCLUDED.market_c, confidence = EXCLUDED.confidence,
    sample_size = EXCLUDED.sample_size, computed_at = EXCLUDED.computed_at,
    inputs = EXCLUDED.inputs
"""

REGION_SQL = """
WITH o AS (   -- median of the same item on the region's other houses
    SELECT v.house_id, v.item_id,
           percentile_disc(0.5) WITHIN GROUP (ORDER BY x.market_c) AS others_c,
           count(x.market_c) AS others_n
    FROM calc.item_value v
    LEFT JOIN calc.item_value x
           ON x.item_id = v.item_id AND x.house_id / 10000 = v.house_id / 10000 AND x.house_id <> v.house_id
    GROUP BY v.house_id, v.item_id
),
rg AS (       -- median across every house in the region
    SELECT house_id / 10000 AS region, item_id,
           percentile_disc(0.5) WITHIN GROUP (ORDER BY market_c) AS region_c
    FROM calc.item_value GROUP BY 1, 2
)
UPDATE calc.item_value v
SET region_c = rg.region_c,
    confidence = v.confidence * CASE WHEN o.others_n >= 3 AND v.market_c > 20 * o.others_c THEN 0.2 ELSE 1 END,
    inputs = v.inputs
             || jsonb_build_object('region_houses_compared', o.others_n, 'region_others_median', o.others_c)
             || CASE WHEN o.others_n >= 3 AND v.market_c > 20 * o.others_c
                     THEN jsonb_build_object('flags', (v.inputs -> 'flags') || '["far_above_region"]'::jsonb)
                     ELSE '{}'::jsonb END
FROM o, rg
WHERE o.house_id = v.house_id AND o.item_id = v.item_id
  AND rg.region = v.house_id / 10000 AND rg.item_id = v.item_id
"""

PRUNE_VALUE_SQL = "DELETE FROM calc.item_value WHERE computed_at < %s"

MIN_FINISHED_LISTINGS = 10      # near-market listings that sold or expired before a sell rate is shown

SALES_SQL = """
WITH t AS (   -- days each house has been tracked, up to 7
    SELECT house_id, least(7.0, extract(epoch FROM (last_taken - tracking_since)) / 86400.0) AS days
    FROM market.listing_state
),
s AS (
    SELECT house_id, item_id, sum(sold_qty) AS sold_qty,
           sum(near_sold) AS near_sold, sum(near_sold + near_expired) AS near_done
    FROM market.sale_daily
    WHERE day > (now() AT TIME ZONE 'UTC')::date - 7
    GROUP BY house_id, item_id
),
x AS (
    SELECT v.house_id, v.item_id, t.days, s.sold_qty, s.near_sold, s.near_done
    FROM calc.item_value v JOIN t USING (house_id) LEFT JOIN s USING (house_id, item_id)
)
UPDATE calc.item_value v
SET sold_per_day = CASE WHEN x.days >= 1 THEN coalesce(x.sold_qty, 0) / x.days END,
    sell_through = CASE WHEN x.near_done >= %(min_done)s THEN x.near_sold::real / x.near_done END,
    inputs = v.inputs || jsonb_build_object(
        'sales', jsonb_build_object('days_tracked', round(x.days::numeric, 1),
                                    'sold_7d', coalesce(x.sold_qty, 0),
                                    'near_market_sold', coalesce(x.near_sold, 0),
                                    'near_market_finished', coalesce(x.near_done, 0),
                                    'method', 'listings followed between snapshots; cancellations count as sales'))
FROM x
WHERE v.house_id = x.house_id AND v.item_id = x.item_id
"""

TREND_SQL = """
WITH h AS (
    SELECT house_id, item_id, hour, p5_c
    FROM market.price_hourly
    WHERE hour > now() - INTERVAL '7 days 6 hours'
),
med AS (
    SELECT house_id, item_id, percentile_disc(0.5) WITHIN GROUP (ORDER BY p5_c) AS m
    FROM h GROUP BY house_id, item_id
),
c AS (   -- hours with troll prices removed
    SELECT h.* FROM h JOIN med USING (house_id, item_id) WHERE h.p5_c <= 10 * med.m
),
a AS (
    SELECT house_id, item_id,
           (array_agg(p5_c ORDER BY hour DESC))[1] AS last_c,
           (array_agg(p5_c ORDER BY hour DESC) FILTER (
               WHERE hour <= now() - INTERVAL '24 hours' AND hour > now() - INTERVAL '27 hours'))[1] AS p_24h,
           (array_agg(p5_c ORDER BY hour DESC) FILTER (
               WHERE hour <= now() - INTERVAL '7 days' AND hour > now() - INTERVAL '7 days 6 hours'))[1] AS p_7d,
           max(p5_c) FILTER (WHERE hour > now() - INTERVAL '24 hours') AS high_24h_c,
           min(p5_c) FILTER (WHERE hour > now() - INTERVAL '24 hours') AS low_24h_c,
           max(p5_c) FILTER (WHERE hour > now() - INTERVAL '7 days')   AS high_7d_c,
           min(p5_c) FILTER (WHERE hour > now() - INTERVAL '7 days')   AS low_7d_c,
           avg(p5_c) FILTER (WHERE hour > now() - INTERVAL '7 days')   AS avg_7d_c
    FROM c GROUP BY house_id, item_id
),
dm AS (  -- median daily close, to spot troll highs/lows inside daily candles
    SELECT house_id, item_id, percentile_disc(0.5) WITHIN GROUP (ORDER BY close_c) AS m
    FROM market.price_daily WHERE day > current_date - 365 GROUP BY house_id, item_id
),
dd AS (  -- a day whose high (or low) is a troll price falls back to its close
    SELECT p.house_id, p.item_id, p.day, p.close_c,
           CASE WHEN p.high_c <= 10 * dm.m THEN p.high_c ELSE p.close_c END AS hi,
           CASE WHEN p.low_c * 10 >= dm.m  THEN p.low_c  ELSE p.close_c END AS lo
    FROM market.price_daily p JOIN dm USING (house_id, item_id)
    WHERE p.day > current_date - 365
),
d AS (
    SELECT house_id, item_id,
           max(hi) FILTER (WHERE day > current_date - 30)  AS high_30d_c,
           min(lo) FILTER (WHERE day > current_date - 30)  AS low_30d_c,
           max(hi)                                         AS high_1y_c,
           min(lo)                                         AS low_1y_c,
           avg(close_c) FILTER (WHERE day > current_date - 30) AS avg_30d_c,
           (array_agg(close_c ORDER BY day DESC) FILTER (
               WHERE day = current_date - 30))[1]               AS p_30d
    FROM dd
    GROUP BY house_id, item_id
),
vol AS (
    SELECT house_id, item_id, CASE WHEN count(chg) >= 5 THEN stddev_samp(chg) END AS volatility_30d
    FROM (
        SELECT house_id, item_id,
               close_c::float8 / NULLIF(lag(close_c) OVER (PARTITION BY house_id, item_id ORDER BY day), 0) - 1 AS chg
        FROM market.price_daily
        WHERE day > current_date - 31 AND day < current_date   -- whole days only
    ) x
    GROUP BY house_id, item_id
)
INSERT INTO calc.item_trend (house_id, item_id, last_c, change_24h, change_7d, change_30d,
    high_24h_c, low_24h_c, high_7d_c, low_7d_c, high_30d_c, low_30d_c, high_1y_c, low_1y_c,
    avg_7d_c, avg_30d_c, volatility_30d, sold_7d, sold_prev_7d, computed_at)
SELECT a.house_id, a.item_id, a.last_c,
       a.last_c::float8 / NULLIF(a.p_24h, 0) - 1,
       a.last_c::float8 / NULLIF(a.p_7d, 0) - 1,
       a.last_c::float8 / NULLIF(d.p_30d, 0) - 1,
       a.high_24h_c, a.low_24h_c, a.high_7d_c, a.low_7d_c,
       d.high_30d_c, d.low_30d_c, d.high_1y_c, d.low_1y_c,
       round(a.avg_7d_c)::bigint, round(d.avg_30d_c)::bigint, vol.volatility_30d,
       NULL, NULL, now()
FROM a
LEFT JOIN d   USING (house_id, item_id)
LEFT JOIN vol USING (house_id, item_id)
ON CONFLICT (house_id, item_id) DO UPDATE SET
    last_c = EXCLUDED.last_c, change_24h = EXCLUDED.change_24h, change_7d = EXCLUDED.change_7d,
    change_30d = EXCLUDED.change_30d, high_24h_c = EXCLUDED.high_24h_c, low_24h_c = EXCLUDED.low_24h_c,
    high_7d_c = EXCLUDED.high_7d_c, low_7d_c = EXCLUDED.low_7d_c, high_30d_c = EXCLUDED.high_30d_c,
    low_30d_c = EXCLUDED.low_30d_c, high_1y_c = EXCLUDED.high_1y_c, low_1y_c = EXCLUDED.low_1y_c,
    avg_7d_c = EXCLUDED.avg_7d_c, avg_30d_c = EXCLUDED.avg_30d_c,
    volatility_30d = EXCLUDED.volatility_30d, computed_at = EXCLUDED.computed_at
"""

PRUNE_TREND_SQL = "DELETE FROM calc.item_trend WHERE computed_at < %s"

# Units bought in the last 7 days and the 7 before, once that much is tracked.
TREND_SALES_SQL = """
UPDATE calc.item_trend r
SET sold_7d = CASE WHEN st.last_taken - st.tracking_since >= INTERVAL '7 days' THEN
                  coalesce((SELECT sum(sold_qty) FROM market.sale_daily d WHERE d.house_id = r.house_id
                            AND d.item_id = r.item_id AND d.day > (now() AT TIME ZONE 'UTC')::date - 7), 0) END,
    sold_prev_7d = CASE WHEN st.last_taken - st.tracking_since >= INTERVAL '14 days' THEN
                  coalesce((SELECT sum(sold_qty) FROM market.sale_daily d WHERE d.house_id = r.house_id
                            AND d.item_id = r.item_id AND d.day > (now() AT TIME ZONE 'UTC')::date - 14
                            AND d.day <= (now() AT TIME ZONE 'UTC')::date - 7), 0) END
FROM market.listing_state st
WHERE st.house_id = r.house_id AND st.last_taken - st.tracking_since >= INTERVAL '7 days'
"""


# ---------------------------------------------------------------------------
# Step 3: craft cost, profit and break-even per recipe per house.
#   unit cost of each reagent = the cheapest of
#     buy   : its market value on this house (troll-flagged or confidence < 0.3 not used)
#     vendor: a confirmed vendor price (game.vendor_item, from the addon)
#     craft : its own recipe's cost / yield, only with the SAME profession (a tailor
#             makes bolts, not dyes) and never via cooldown recipes (Mooncloth,
#             transmutes); worked out repeatedly so cloth -> bolt -> shirt resolves
#   cost_c       = sum of reagents x unit cost (whole craft)
#   value_c      = market value of the output x average yield (NULL for enchants)
#   profit_c     = value_c x (1 - AH cut) - cost_c
#   break_even_c = lowest price per item that loses nothing once sold:
#                  ceil(cost per item / (1 - AH cut)). The deposit is refunded on a
#                  sale, so it is not in break-even; it is shown in mats as the risk
#                  if the listing does not sell.
# A recipe with any reagent that has no usable price is skipped, never guessed.
# ---------------------------------------------------------------------------
def compute_crafts(conn, started):
    import math
    from collections import defaultdict
    from psycopg.types.json import Jsonb

    rule = conn.execute("SELECT cut_pct, deposit_factor, verified FROM game.ah_rule WHERE duration_h = 24").fetchone()
    if rule is None:
        log("crafts: no game.ah_rule row for 24h listings, skipped")
        return 0, 0
    cut, dep_factor, rule_verified = float(rule[0]), float(rule[1]), rule[2]

    recipes, prof_of, no_chain = {}, {}, set()
    for rid, out, lo, hi, prof, cd in conn.execute(
            "SELECT recipe_id, output_item_id, yield_min, yield_max, profession_id, "
            "cooldown OR name LIKE 'Transmute%%' FROM game.recipe WHERE in_forever"):
        recipes[rid] = (out, (lo + hi) / 2.0)
        prof_of[rid] = prof
        if cd:
            no_chain.add(rid)            # cooldown recipes cannot supply reagents in bulk
    reagents = defaultdict(list)
    for rid, iid, qty in conn.execute("SELECT recipe_id, item_id, qty FROM game.recipe_reagent"):
        if rid in recipes:
            reagents[rid].append((iid, qty))
    by_prof = defaultdict(list)
    for rid, p in prof_of.items():
        by_prof[p].append(rid)
    vendor = {iid: int(p) for iid, p in conn.execute(
        "SELECT item_id, price_c FROM game.vendor_item WHERE NOT limited")}
    sell = {iid: v for iid, v in conn.execute(
        "SELECT item_id, vendor_sell_c FROM game.item WHERE vendor_sell_c IS NOT NULL")}
    # Soulbound materials (Demonic Rune, Core of Earth from quests...) never reach
    # the AH, so they can't have a price. Rather than drop every craft that needs
    # one, the craft is costed without them and marked "farm" so pages can say so.
    soulbound = {iid for (iid,) in conn.execute(
        "SELECT item_id FROM game.item WHERE meta->>'binding' = 'ON_ACQUIRE'")}

    market = defaultdict(dict)                      # house -> item -> (price, confidence)
    for h, iid, m, conf in conn.execute(
            "SELECT house_id, item_id, market_c, confidence FROM calc.item_value "
            "WHERE market_c IS NOT NULL AND confidence >= 0.3 "
            "AND NOT coalesce(inputs->'flags' ? 'far_above_region', false)"):
        market[h][iid] = (int(m), float(conf))

    rows, skipped = [], 0
    for h, prices in market.items():
        base = {}                                   # item -> (unit cost, how, confidence)
        for iid, (m, conf) in prices.items():
            base[iid] = (m, "buy", conf)
        # Vendor staples (thread, dye, vials, flux, spices, bait) are always bought
        # from the vendor at its fixed price: always in stock, and an AH listing a
        # few copper cheaper isn't worth relying on.
        for iid, p in vendor.items():
            base[iid] = (p, "vendor", 1.0)
        # A crafter only makes intermediates with their own profession, and never
        # through cooldown recipes (Mooncloth, transmutes). Everything else is bought.
        for prof, rids in by_prof.items():
            best = dict(base)
            chain = [r for r in rids if r not in no_chain and recipes[r][0]]
            for _ in range(6):
                changed = False
                for rid in chain:
                    out, avg_yield = recipes[rid]
                    parts = reagents.get(rid)
                    if not parts or any(i not in best for i, _ in parts):
                        continue
                    unit = sum(best[i][0] * q for i, q in parts) / avg_yield
                    if out not in best or unit < best[out][0] - 1e-9:
                        best[out] = (unit, "craft", min(best[i][2] for i, _ in parts))
                        changed = True
                if not changed:
                    break
            for rid in rids:
                out, avg_yield = recipes[rid]
                parts = reagents.get(rid)
                if not parts:
                    continue
                missing = {i for i, _ in parts if i not in best}
                if missing - soulbound or len(missing) == len(parts):
                    skipped += 1                    # a buyable material has no usable price
                    continue
                cost = math.ceil(sum(best[i][0] * q for i, q in parts if i not in missing))
                mats = [{"item_id": i, "qty": q, "how": "farm", "unit_c": None, "confidence": None}
                        if i in missing else
                        {"item_id": i, "qty": q, "how": best[i][1], "unit_c": math.ceil(best[i][0]),
                         "confidence": round(best[i][2], 2)} for i, q in parts]
                value = profit = be = None
                if out and out in prices:
                    value = round(prices[out][0] * avg_yield)
                    profit = math.floor(value * (1 - cut)) - cost
                if out:
                    be = math.ceil(cost / avg_yield / (1 - cut))
                deposit = max(1, math.floor(sell.get(out, 0) * dep_factor)) if out else None
                rows.append((h, rid, cost, value, profit, be,
                             Jsonb({"reagents": mats, "avg_yield": avg_yield, "ah_cut": cut,
                                    "deposit_24h_c": deposit, "rules_confirmed": rule_verified,
                                    "cooldown": rid in no_chain,
                                    "farm": sorted(missing)}),
                             started))
    with conn.cursor() as cur:
        cur.execute("CREATE TEMP TABLE t_craft (LIKE calc.craft) ON COMMIT DROP")
        with cur.copy("COPY t_craft (house_id, recipe_id, cost_c, value_c, profit_c, break_even_c, mats, computed_at) "
                      "FROM STDIN") as cp:
            for r in rows:
                cp.write_row(r)
        cur.execute("INSERT INTO calc.craft SELECT * FROM t_craft ON CONFLICT (house_id, recipe_id) DO UPDATE SET "
                    "cost_c = EXCLUDED.cost_c, value_c = EXCLUDED.value_c, profit_c = EXCLUDED.profit_c, "
                    "break_even_c = EXCLUDED.break_even_c, mats = EXCLUDED.mats, computed_at = EXCLUDED.computed_at")
        cur.execute("DELETE FROM calc.craft WHERE computed_at < %s", (started,))
    return len(rows), skipped


def main() -> int:
    force = "--force" in sys.argv
    with psycopg.connect(DSN) as conn:
        newest = conn.execute(
            "SELECT max(seen_at) FROM market.price_latest WHERE source = 'blizzard'").fetchone()[0]
        last_ok = conn.execute(
            "SELECT max(started_at) FROM ops.job_run WHERE job = 'price' AND status = 'ok'").fetchone()[0]
        # A recipe change (hotfix) also needs a run, even when Blizzard hasn't published new auction data
        recipe_changed = conn.execute("SELECT max(changed_at) FROM game.recipe_change").fetchone()[0]
        if not force and newest is not None and last_ok is not None and newest <= last_ok and \
                (recipe_changed is None or recipe_changed <= last_ok):
            log(f"no new data since {last_ok:%H:%M}Z, nothing to do")
            return 0
        run_id, started = conn.execute(
            "INSERT INTO ops.job_run (job) VALUES ('price') RETURNING run_id, started_at").fetchone()
        conn.commit()
        try:
            t0 = time.monotonic()
            with conn.transaction():
                conn.execute("SET LOCAL work_mem = '256MB'")
                n_val = conn.execute(VALUE_SQL).rowcount
                conn.execute(REGION_SQL)
                conn.execute(PRUNE_VALUE_SQL, (started,))
                conn.execute(SALES_SQL, {"min_done": MIN_FINISHED_LISTINGS})
                t1 = time.monotonic()
                n_trend = conn.execute(TREND_SQL).rowcount
                conn.execute(PRUNE_TREND_SQL, (started,))
                conn.execute(TREND_SALES_SQL)
                t2 = time.monotonic()
                n_craft, n_skip = compute_crafts(conn, started)
                conn.execute("UPDATE ops.job_run SET ended_at = now(), status = 'ok', rows = %s WHERE run_id = %s",
                             (n_val + n_trend + n_craft, run_id))
            log(f"values: {n_val:,} items in {t1 - t0:.1f}s, trends: {n_trend:,} items in {t2 - t1:.1f}s, "
                f"crafts: {n_craft:,} recipe prices in {time.monotonic() - t2:.1f}s "
                f"({n_skip:,} skipped: a reagent has no usable price)")
            return 0
        except Exception as e:
            conn.rollback()
            conn.execute("UPDATE ops.job_run SET ended_at = now(), status = 'failed', error = %s WHERE run_id = %s",
                         (str(e)[:500], run_id))
            conn.commit()
            log(f"ERROR {e}")
            return 1


if __name__ == "__main__":
    sys.exit(main())
