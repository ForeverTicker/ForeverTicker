#!/usr/bin/env python3
"""ForeverTicker v2 collector: Blizzard WoW Forever auction snapshots -> Postgres.

Every run checks all 24 auction houses. A house is downloaded only when Blizzard
has published a newer snapshot (If-Modified-Since), so frequent runs are cheap.
For each new snapshot it writes, in one transaction per house:
  market.snapshot       one row per snapshot
  market.price_hourly   min, 5th-percentile price and quantity per item
  market.price_latest   current price per item (never overwrites a fresher crowd price)
  market.depth_latest   every current listing per item, cheapest first
  market.price_daily    today's candle per item, rebuilt from the hourly rows
  ops.feed_state        Last-Modified per feed
  ops.job_run           one row per house per run
Secrets come from the environment (systemd EnvironmentFile), never from code.
"""
import fcntl
import os
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import psycopg
import requests

REGION_OFFSETS = {"us": 0, "eu": 10000, "kr": 20000, "tw": 30000}
REGION_HOUSES = {
    "us": [110, 111, 113, 114, 119, 120, 123, 124],
    "eu": [110, 111, 113, 114, 119, 120, 123, 124],
    "kr": [110, 111, 113, 114],
    "tw": [110, 111, 113, 114],
}
# house number -> (ruleset, faction), the same in every region
HOUSE_KIND = {
    110: ("PvP", "Alliance"), 113: ("PvP", "Horde"),
    111: ("PvE", "Alliance"), 114: ("PvE", "Horde"),
    123: ("RP-PvP", "Alliance"), 124: ("RP-PvP", "Horde"),
    119: ("RP", "Alliance"), 120: ("RP", "Horde"),
}
LOCK_PATH = "/run/foreverticker/collector.lock"
DSN = os.environ.get("FT_DSN", "dbname=forever")


def log(msg: str) -> None:
    print(f"{datetime.now(timezone.utc):%Y-%m-%dT%H:%M:%SZ} {msg}", flush=True)


def get_token(cid: str, secret: str) -> str:
    r = requests.post("https://oauth.battle.net/token", data={"grant_type": "client_credentials"},
                      auth=(cid, secret), timeout=30)
    r.raise_for_status()
    return r.json()["access_token"]


def bnet_get(session, url, headers, ims=None):
    hdr = dict(headers)
    if ims:
        hdr["If-Modified-Since"] = ims
    r = None
    for attempt in range(4):
        r = session.get(url, headers=hdr, timeout=60)
        if r.status_code == 429 or r.status_code >= 500:
            time.sleep(2 * (attempt + 1))
            continue
        return r
    return r


def p5_of(pairs):
    """pairs sorted by price: [(unit_price, qty), ...] -> (p5, min, total_qty)."""
    total = sum(q for _, q in pairs)
    target = max(1, int(total * 0.05))
    seen = 0
    for price, qty in pairs:
        seen += qty
        if seen >= target:
            return price, pairs[0][0], total
    return pairs[-1][0], pairs[0][0], total


def ladder_of(pairs):
    """Merge equal prices: sorted [(price, qty)] -> ([prices], [qtys])."""
    prices, qtys = [], []
    for price, qty in pairs:
        if prices and prices[-1] == price:
            qtys[-1] += qty
        else:
            prices.append(price)
            qtys.append(qty)
    return prices, qtys


def seed_houses(conn):
    with conn.cursor() as cur:
        for region, nums in REGION_HOUSES.items():
            for n in nums:
                ruleset, faction = HOUSE_KIND[n]
                cur.execute(
                    "INSERT INTO game.house (house_id, region, ruleset, faction) VALUES (%s,%s,%s,%s) "
                    "ON CONFLICT (house_id) DO NOTHING",
                    (REGION_OFFSETS[region] + n, region, ruleset, faction))
    conn.commit()


def feed_lm(conn, key):
    row = conn.execute("SELECT last_modified FROM ops.feed_state WHERE feed_key=%s", (key,)).fetchone()
    return row[0] if row else None


def save_feed(conn, key, lm, changed):
    conn.execute(
        "INSERT INTO ops.feed_state (feed_key, last_modified, last_check_at, last_change_at) "
        "VALUES (%s, %s, now(), CASE WHEN %s THEN now() END) "
        "ON CONFLICT (feed_key) DO UPDATE SET last_check_at = now(), "
        "last_modified = COALESCE(EXCLUDED.last_modified, ops.feed_state.last_modified), "
        "last_change_at = CASE WHEN %s THEN now() ELSE ops.feed_state.last_change_at END",
        (key, lm, changed, changed))


TIME_LEFT = {"SHORT": 1, "MEDIUM": 2, "LONG": 3, "VERY_LONG": 4}
NEAR_MARKET = 1.10          # a listing within 10% of the item's cheap end (p5) when first seen

# How a listing that vanished between two snapshots is counted. Blizzard's
# time-left buckets: SHORT < 30 min, MEDIUM 30 min-2 h, LONG 2-12 h, VERY_LONG 12-48 h.
#   sold    : it still had more time left than the gap between snapshots, so it
#             didn't run out; it was bought (or cancelled; those look the same)
#   expired : it was in its last 30 minutes (SHORT); counted as unsold, which errs
#             on the side of a lower sell rate
#   unclear : MEDIUM with a gap over 30 minutes, or any gap longer than the time
#             it had left; not counted either way
FATE_SQL = """
    CASE WHEN g.time_left = 4 AND %(gap)s <= INTERVAL '12 hours'   THEN 'sold'
         WHEN g.time_left = 3 AND %(gap)s <= INTERVAL '2 hours'    THEN 'sold'
         WHEN g.time_left = 2 AND %(gap)s <= INTERVAL '30 minutes' THEN 'sold'
         WHEN g.time_left = 1                                       THEN 'expired'
         ELSE 'unclear' END"""


def track_listings(conn, house, taken, live):
    """Compare this snapshot's listings with the last one and record what happened
    to the ones that are gone. Runs inside the snapshot's transaction."""
    state = conn.execute("SELECT last_taken FROM market.listing_state WHERE house_id = %s", (house,)).fetchone()
    if state and taken <= state[0]:
        return                                      # an older or repeated snapshot: nothing new
    conn.execute("CREATE TEMP TABLE IF NOT EXISTS t_live (auction_id bigint, item_id int, unit_c bigint, qty int,"
                 " time_left smallint) ON COMMIT DELETE ROWS")
    with conn.cursor().copy("COPY t_live FROM STDIN") as cp:
        for aid, (item, unit, qty, tl) in live.items():
            cp.write_row((aid, item, unit, qty, tl))
    conn.execute("CREATE INDEX IF NOT EXISTS t_live_id ON t_live (auction_id)")
    day = taken.date()
    if state:
        gap = taken - state[0]
        # partial buys (commodities): the same listing with fewer units
        conn.execute(
            "INSERT INTO market.sale_daily (house_id, item_id, day, sold_qty) "
            "SELECT %(h)s, l.item_id, %(d)s, sum(l.qty - t.qty) FROM market.listing_live l "
            "JOIN t_live t ON t.auction_id = l.auction_id "
            "WHERE l.house_id = %(h)s AND t.qty < l.qty GROUP BY l.item_id "
            "ON CONFLICT (house_id, item_id, day) DO UPDATE SET sold_qty = market.sale_daily.sold_qty + EXCLUDED.sold_qty",
            {"h": house, "d": day})
        conn.execute(
            "WITH g AS (DELETE FROM market.listing_live l WHERE l.house_id = %(h)s "
            "           AND NOT EXISTS (SELECT 1 FROM t_live t WHERE t.auction_id = l.auction_id) RETURNING l.*), "
            "f AS (SELECT g.item_id, g.qty, g.near_market, " + FATE_SQL + " AS fate FROM g) "
            "INSERT INTO market.sale_daily (house_id, item_id, day, sold_qty, sold, expired, near_sold, near_expired, unclear) "
            "SELECT %(h)s, item_id, %(d)s, coalesce(sum(qty) FILTER (WHERE fate = 'sold'), 0), "
            "count(*) FILTER (WHERE fate = 'sold'), count(*) FILTER (WHERE fate = 'expired'), "
            "count(*) FILTER (WHERE fate = 'sold' AND near_market), count(*) FILTER (WHERE fate = 'expired' AND near_market), "
            "count(*) FILTER (WHERE fate = 'unclear') FROM f GROUP BY item_id "
            "ON CONFLICT (house_id, item_id, day) DO UPDATE SET "
            "sold_qty = market.sale_daily.sold_qty + EXCLUDED.sold_qty, sold = market.sale_daily.sold + EXCLUDED.sold, "
            "expired = market.sale_daily.expired + EXCLUDED.expired, "
            "near_sold = market.sale_daily.near_sold + EXCLUDED.near_sold, "
            "near_expired = market.sale_daily.near_expired + EXCLUDED.near_expired, "
            "unclear = market.sale_daily.unclear + EXCLUDED.unclear",
            {"h": house, "d": day, "gap": gap})
        conn.execute(
            "UPDATE market.listing_live l SET qty = t.qty, time_left = t.time_left FROM t_live t "
            "WHERE l.house_id = %s AND l.auction_id = t.auction_id AND (l.qty <> t.qty OR l.time_left <> t.time_left)",
            (house,))
    else:
        conn.execute("DELETE FROM market.listing_live WHERE house_id = %s", (house,))
    conn.execute(
        "INSERT INTO market.listing_live (house_id, auction_id, item_id, unit_c, qty, time_left, first_seen, near_market) "
        "SELECT %(h)s, t.auction_id, t.item_id, t.unit_c, t.qty, t.time_left, %(taken)s, "
        "       t.unit_c <= coalesce(p.p5_c, t.unit_c) * %(near)s "
        "FROM t_live t LEFT JOIN t_hourly p ON p.item_id = t.item_id "
        "ON CONFLICT (house_id, auction_id) DO NOTHING",
        {"h": house, "taken": taken, "near": NEAR_MARKET})
    conn.execute(
        "INSERT INTO market.listing_state (house_id, tracking_since, last_taken) VALUES (%s, %s, %s) "
        "ON CONFLICT (house_id) DO UPDATE SET last_taken = EXCLUDED.last_taken", (house, taken, taken))


def collect_house(conn, session, token, region, num, force=False):
    house = REGION_OFFSETS[region] + num
    run_id = conn.execute("INSERT INTO ops.job_run (job, house_id) VALUES ('collect', %s) RETURNING run_id",
                          (house,)).fetchone()[0]
    conn.commit()
    try:
        headers = {"Authorization": f"Bearer {token}", "Accept-Encoding": "gzip"}
        ns = f"dynamic-forever-{region}"
        base = f"https://{region}.api.blizzard.com/data/wow/ruleset/1/auctions/{num}"
        reg_key, com_key = f"bnet:{house}:reg", f"bnet:{house}:com"
        reg = bnet_get(session, f"{base}?namespace={ns}", headers, None if force else feed_lm(conn, reg_key))
        com = bnet_get(session, f"{base}/commodities?namespace={ns}", headers, None if force else feed_lm(conn, com_key))
        if reg.status_code not in (200, 304):
            reg.raise_for_status()
        if com.status_code not in (200, 304, 404):
            com.raise_for_status()
        if reg.status_code == 304 and com.status_code in (304, 404):
            save_feed(conn, reg_key, None, False)
            save_feed(conn, com_key, None, False)
            conn.execute("UPDATE ops.job_run SET ended_at=now(), status='ok', rows=0 WHERE run_id=%s", (run_id,))
            conn.commit()
            return "unchanged"
        # one side changed: fetch the other in full so the snapshot is complete
        if reg.status_code == 304:
            reg = bnet_get(session, f"{base}?namespace={ns}", headers)
            reg.raise_for_status()
        if com.status_code == 304:
            com = bnet_get(session, f"{base}/commodities?namespace={ns}", headers)

        by_item = defaultdict(list)
        live = {}                                   # auction id -> (item, unit, qty, time left)
        auctions = 0
        for a in reg.json().get("auctions", []):
            buyout, qty = a.get("buyout"), a.get("quantity", 1)
            if buyout and buyout > 0 and qty > 0:
                by_item[a["item"]["id"]].append((buyout // qty, qty))
                auctions += 1
                if a.get("id") and a.get("time_left") in TIME_LEFT:
                    live[a["id"]] = (a["item"]["id"], buyout // qty, qty, TIME_LEFT[a["time_left"]])
        if com.status_code == 200:
            for a in com.json().get("auctions", []):
                unit, qty = a.get("unit_price"), a.get("quantity", 1)
                if unit and unit > 0 and qty > 0:
                    by_item[a["item"]["id"]].append((unit, qty))
                    auctions += 1
                    if a.get("id") and a.get("time_left") in TIME_LEFT:
                        live[a["id"]] = (a["item"]["id"], unit, qty, TIME_LEFT[a["time_left"]])

        lm_hdr = reg.headers.get("Last-Modified")
        taken = parsedate_to_datetime(lm_hdr) if lm_hdr else datetime.now(timezone.utc)
        hour = taken.replace(minute=0, second=0, microsecond=0)

        hourly, depth = [], []
        for item, pairs in by_item.items():
            pairs.sort()
            p5, mn, qty = p5_of(pairs)
            hourly.append((house, item, hour, mn, p5, qty))
            prices, qtys = ladder_of(pairs)
            depth.append((house, item, taken, prices, qtys))

        with conn.transaction():
            conn.execute(
                "INSERT INTO market.snapshot (house_id, taken_at, auctions, items) VALUES (%s,%s,%s,%s) "
                "ON CONFLICT (house_id, taken_at) DO NOTHING", (house, taken, auctions, len(by_item)))
            conn.execute("CREATE TEMP TABLE IF NOT EXISTS t_hourly (house_id smallint, item_id int, hour timestamptz,"
                         " min_c bigint, p5_c bigint, qty int) ON COMMIT DELETE ROWS")
            with conn.cursor().copy("COPY t_hourly FROM STDIN") as cp:
                for row in hourly:
                    cp.write_row(row)
            conn.execute(
                "INSERT INTO market.price_hourly SELECT * FROM t_hourly "
                "ON CONFLICT (house_id, item_id, hour) DO UPDATE SET min_c=EXCLUDED.min_c, p5_c=EXCLUDED.p5_c, qty=EXCLUDED.qty")
            conn.execute(
                "INSERT INTO market.price_latest (house_id, item_id, min_c, p5_c, qty, seen_at, source) "
                "SELECT house_id, item_id, min_c, p5_c, qty, %s, 'blizzard' FROM t_hourly "
                "ON CONFLICT (house_id, item_id) DO UPDATE SET min_c=EXCLUDED.min_c, p5_c=EXCLUDED.p5_c, "
                "qty=EXCLUDED.qty, seen_at=EXCLUDED.seen_at, source='blizzard' "
                "WHERE market.price_latest.seen_at <= EXCLUDED.seen_at", (taken,))
            # items with no listings in this snapshot: show zero stock, keep the last price
            conn.execute(
                "UPDATE market.price_latest p SET qty = 0, seen_at = %s, source = 'blizzard' "
                "WHERE p.house_id = %s AND p.seen_at < %s "
                "AND NOT EXISTS (SELECT 1 FROM t_hourly t WHERE t.item_id = p.item_id)", (taken, house, taken))
            conn.execute("CREATE TEMP TABLE IF NOT EXISTS t_depth (house_id smallint, item_id int, seen_at timestamptz,"
                         " prices bigint[], qtys int[]) ON COMMIT DELETE ROWS")
            with conn.cursor().copy("COPY t_depth FROM STDIN") as cp:
                for row in depth:
                    cp.write_row(row)
            # newer crowd ladders win; items gone from this snapshot lose their old Blizzard ladder
            conn.execute(
                "INSERT INTO market.depth_latest (house_id, item_id, seen_at, source, prices, qtys) "
                "SELECT house_id, item_id, seen_at, 'blizzard', prices, qtys FROM t_depth "
                "ON CONFLICT (house_id, item_id) DO UPDATE SET seen_at=EXCLUDED.seen_at, source='blizzard', "
                "prices=EXCLUDED.prices, qtys=EXCLUDED.qtys WHERE market.depth_latest.seen_at <= EXCLUDED.seen_at")
            conn.execute(
                "DELETE FROM market.depth_latest d WHERE d.house_id = %s AND d.seen_at < %s "
                "AND NOT EXISTS (SELECT 1 FROM t_depth t WHERE t.item_id = d.item_id)", (house, taken))
            day = hour.date()
            conn.execute(
                "INSERT INTO market.price_daily (house_id, item_id, day, open_c, high_c, low_c, close_c, avg_qty) "
                "SELECT house_id, item_id, %s, (array_agg(p5_c ORDER BY hour))[1], max(p5_c), min(p5_c), "
                "(array_agg(p5_c ORDER BY hour DESC))[1], avg(qty)::int FROM market.price_hourly "
                "WHERE house_id = %s AND hour >= (%s::date)::timestamp AT TIME ZONE 'UTC' AND hour < (%s::date + 1)::timestamp AT TIME ZONE 'UTC' GROUP BY house_id, item_id "
                "ON CONFLICT (house_id, item_id, day) DO UPDATE SET open_c=EXCLUDED.open_c, high_c=EXCLUDED.high_c, "
                "low_c=EXCLUDED.low_c, close_c=EXCLUDED.close_c, avg_qty=EXCLUDED.avg_qty",
                (day, house, day, day))
            track_listings(conn, house, taken, live)
            save_feed(conn, reg_key, reg.headers.get("Last-Modified"), True)
            if com.status_code == 200:
                save_feed(conn, com_key, com.headers.get("Last-Modified"), True)
            conn.execute("UPDATE ops.job_run SET ended_at=now(), status='ok', rows=%s WHERE run_id=%s",
                         (len(hourly), run_id))
        log(f"{region.upper()} {num} (house {house}): {len(hourly):,} items from {auctions:,} listings, snapshot {taken:%H:%M}Z")
        return "updated"
    except Exception as e:
        conn.rollback()
        conn.execute("UPDATE ops.job_run SET ended_at=now(), status='failed', error=%s WHERE run_id=%s",
                     (str(e)[:500], run_id))
        conn.commit()
        raise


def main():
    force = "--force" in sys.argv
    os.makedirs(os.path.dirname(LOCK_PATH), exist_ok=True)
    lock = open(LOCK_PATH, "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        log("another collector run is active; exiting")
        return
    cid, secret = os.environ.get("BNET_CLIENT_ID"), os.environ.get("BNET_CLIENT_SECRET")
    if not cid or not secret:
        sys.exit("BNET_CLIENT_ID / BNET_CLIENT_SECRET missing from the environment file")
    token = get_token(cid, secret)
    session = requests.Session()
    counts = defaultdict(int)
    with psycopg.connect(DSN) as conn:
        seed_houses(conn)
        for region, nums in REGION_HOUSES.items():
            for num in nums:
                try:
                    counts[collect_house(conn, session, token, region, num, force)] += 1
                except Exception as e:
                    counts["failed"] += 1
                    log(f"ERROR {region.upper()} {num}: {e}")
                time.sleep(0.2)
    log(f"run done: updated={counts['updated']} unchanged={counts['unchanged']} failed={counts['failed']}")
    if counts["failed"] and not counts["updated"] and not counts["unchanged"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
