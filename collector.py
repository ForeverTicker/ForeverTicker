#!/usr/bin/env python3
import argparse
import os
import sqlite3
import sys
from collections import defaultdict
from datetime import datetime, timezone
import requests

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "foreverticker.db")
ENV_PATH = os.path.join(BASE_DIR, ".env")


def load_env(path: str):
    if not os.path.exists(path):
        return
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())


def get_token(client_id: str, client_secret: str) -> str:
    resp = requests.post(
        "https://oauth.battle.net/token",
        auth=(client_id, client_secret),
        data={"grant_type": "client_credentials"},
        timeout=15,
    )
    resp.raise_for_status()
    return resp.json()["access_token"]


def init_db(conn: sqlite3.Connection):
    conn.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS hourly_ticks (
            house_id    INTEGER NOT NULL,
            item_id     INTEGER NOT NULL,
            ts          INTEGER NOT NULL,
            p5_copper   INTEGER NOT NULL,
            min_copper  INTEGER NOT NULL,
            total_qty   INTEGER NOT NULL,
            PRIMARY KEY (house_id, item_id, ts)
        );
        CREATE INDEX IF NOT EXISTS idx_ticks_lookup
            ON hourly_ticks (house_id, item_id, ts);

        CREATE TABLE IF NOT EXISTS daily_ohlc (
            house_id    INTEGER NOT NULL,
            item_id     INTEGER NOT NULL,
            day         TEXT NOT NULL,
            open_c      INTEGER NOT NULL,
            high_c      INTEGER NOT NULL,
            low_c       INTEGER NOT NULL,
            close_c     INTEGER NOT NULL,
            avg_qty     INTEGER NOT NULL,
            ticks       INTEGER NOT NULL,
            PRIMARY KEY (house_id, item_id, day)
        );
    """)
    conn.commit()


def compute_p5_price(price_qty_pairs: list[tuple[int, int]]) -> tuple[int, int, int]:
    price_qty_pairs.sort(key=lambda x: x[0])
    min_copper = price_qty_pairs[0][0]
    total_qty = sum(q for _, q in price_qty_pairs)
    target_unit = max(1, int(total_qty * 0.05))

    seen = 0
    p5_copper = min_copper
    for price, qty in price_qty_pairs:
        seen += qty
        if seen >= target_unit:
            p5_copper = price
            break
    return p5_copper, min_copper, total_qty


def discover_houses(region: str, token: str):
    headers = {"Authorization": f"Bearer {token}", "Accept-Encoding": "gzip"}
    ns = f"dynamic-forever-{region}"
    url = f"https://{region}.api.blizzard.com/data/wow/ruleset/1/auctions/index?namespace={ns}&locale=en_US"
    r = requests.get(url, headers=headers, timeout=20)
    r.raise_for_status()
    houses = r.json().get("auctions", [])

    print(f"\nFound {len(houses)} auction houses in {ns}:\n")
    print(f"{'House ID':>8} | {'Name':28} | {'Regular':>8} | {'Commodities':>11}")
    print("-" * 66)

    for h in sorted(houses, key=lambda x: x["id"]):
        hid = h["id"]
        name = h.get("name", "Unknown")
        reg_url = f"https://{region}.api.blizzard.com/data/wow/ruleset/1/auctions/{hid}?namespace={ns}"
        com_url = f"https://{region}.api.blizzard.com/data/wow/ruleset/1/auctions/{hid}/commodities?namespace={ns}"

        reg_r = requests.get(reg_url, headers=headers, timeout=30)
        reg_cnt = len(reg_r.json().get("auctions", [])) if reg_r.ok else 0

        com_r = requests.get(com_url, headers=headers, timeout=30)
        com_cnt = len(com_r.json().get("auctions", [])) if com_r.ok else 0

        print(f"{hid:>8} | {name:28} | {reg_cnt:>8,} | {com_cnt:>11,}")


REGION_OFFSETS = {"us": 0, "eu": 10000, "kr": 20000, "tw": 30000}


def collect_house(conn: sqlite3.Connection, region: str, token: str, house_id: int):
    db_house_id = REGION_OFFSETS.get(region, 0) + house_id
    headers = {"Authorization": f"Bearer {token}", "Accept-Encoding": "gzip"}
    ns = f"dynamic-forever-{region}"
    by_item: dict[int, list[tuple[int, int]]] = defaultdict(list)

    reg_url = f"https://{region}.api.blizzard.com/data/wow/ruleset/1/auctions/{house_id}?namespace={ns}"
    reg_r = requests.get(reg_url, headers=headers, timeout=45)
    reg_r.raise_for_status()
    for a in reg_r.json().get("auctions", []):
        buyout = a.get("buyout")
        qty = a.get("quantity", 1)
        if buyout and buyout > 0 and qty > 0:
            by_item[a["item"]["id"]].append((buyout // qty, qty))

    com_url = f"https://{region}.api.blizzard.com/data/wow/ruleset/1/auctions/{house_id}/commodities?namespace={ns}"
    com_r = requests.get(com_url, headers=headers, timeout=45)
    if com_r.ok:
        for a in com_r.json().get("auctions", []):
            unit_price = a.get("unit_price")
            qty = a.get("quantity", 1)
            if unit_price and unit_price > 0 and qty > 0:
                by_item[a["item"]["id"]].append((unit_price, qty))

    now = datetime.now(timezone.utc)
    ts = int(now.timestamp())
    day_str = now.strftime("%Y-%m-%d")

    tick_rows = []
    for item_id, pairs in by_item.items():
        p5, mn, total_qty = compute_p5_price(pairs)
        tick_rows.append((db_house_id, item_id, ts, p5, mn, total_qty))

    conn.executemany(
        "INSERT OR REPLACE INTO hourly_ticks VALUES (?, ?, ?, ?, ?, ?)",
        tick_rows,
    )

    conn.execute("""
        INSERT INTO daily_ohlc (house_id, item_id, day, open_c, high_c, low_c, close_c, avg_qty, ticks)
        SELECT
            house_id,
            item_id,
            ? AS day,
            (SELECT p5_copper FROM hourly_ticks t2
             WHERE t2.house_id = t.house_id AND t2.item_id = t.item_id
               AND date(t2.ts, 'unixepoch') = ?
             ORDER BY t2.ts ASC LIMIT 1) AS open_c,
            MAX(p5_copper) AS high_c,
            MIN(p5_copper) AS low_c,
            (SELECT p5_copper FROM hourly_ticks t3
             WHERE t3.house_id = t.house_id AND t3.item_id = t.item_id
               AND date(t3.ts, 'unixepoch') = ?
             ORDER BY t3.ts DESC LIMIT 1) AS close_c,
            CAST(AVG(total_qty) AS INTEGER) AS avg_qty,
            COUNT(*) AS ticks
        FROM hourly_ticks t
        WHERE house_id = ? AND p5_copper > 0 AND date(ts, 'unixepoch') = ?
        GROUP BY house_id, item_id
        ON CONFLICT(house_id, item_id, day) DO UPDATE SET
            open_c  = excluded.open_c,
            high_c  = excluded.high_c,
            low_c   = excluded.low_c,
            close_c = excluded.close_c,
            avg_qty = excluded.avg_qty,
            ticks   = excluded.ticks;
    """, (day_str, day_str, day_str, db_house_id, day_str))

    conn.commit()
    print(f"[{now.isoformat()}] {region.upper()} House {house_id} (db={db_house_id}): saved {len(tick_rows):,} items to {DB_PATH}")


def main():
    load_env(ENV_PATH)
    parser = argparse.ArgumentParser()
    parser.add_argument("--discover", action="store_true", help="List all Forever AH house IDs")
    args = parser.parse_args()

    cid = os.environ.get("BNET_CLIENT_ID")
    csec = os.environ.get("BNET_CLIENT_SECRET")
    region = os.environ.get("BNET_REGION", "us")
    if not cid or not csec:
        sys.exit("Missing BNET_CLIENT_ID or BNET_CLIENT_SECRET in .env")

    token = get_token(cid, csec)

    if args.discover:
        discover_houses(region, token)
        return

    raw_ids = os.environ.get("FOREVER_HOUSE_IDS", "").strip()
    if not raw_ids:
        sys.exit("Set FOREVER_HOUSE_IDS in .env first (run with --discover to find them).")

    house_ids = [int(x.strip()) for x in raw_ids.split(",") if x.strip()]
    conn = sqlite3.connect(DB_PATH)
    init_db(conn)
    raw_regions = os.environ.get("BNET_REGIONS", "us,eu,kr,tw").strip()
    regions = [r.strip().lower() for r in raw_regions.split(",") if r.strip()]
    for reg in regions:
        for hid in house_ids:
            try:
                collect_house(conn, reg, token, hid)
            except Exception as e:
                print(f"[ERROR] {reg.upper()} House {hid} failed: {e}")
    conn.close()


if __name__ == "__main__":
    main()
