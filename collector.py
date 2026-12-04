#!/usr/bin/env python3
import argparse
import fcntl
import os
import sqlite3
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
import requests

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "foreverticker.db")
ENV_PATH = os.path.join(BASE_DIR, ".env")
LOCK_PATH = "/tmp/foreverticker-collector.lock"
# Raw hourly ticks older than this are deleted once a day; daily_ohlc keeps the long history.
TICK_RETENTION_DAYS = int(os.environ.get("TICK_RETENTION_DAYS", "30"))

REGION_OFFSETS = {"us": 0, "eu": 10000, "kr": 20000, "tw": 30000}

# All 24 active Forever auction houses (US/EU have RP & RP-PvP; KR/TW have PvP & PvE)
REGION_HOUSES = {
    "us": [110, 111, 113, 114, 119, 120, 123, 124],
    "eu": [110, 111, 113, 114, 119, 120, 123, 124],
    "kr": [110, 111, 113, 114],
    "tw": [110, 111, 113, 114],
}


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
        PRAGMA busy_timeout=30000;
        CREATE TABLE IF NOT EXISTS hourly_ticks (
            house_id    INTEGER NOT NULL,
            item_id     INTEGER NOT NULL,
            ts          INTEGER NOT NULL,
            p5_copper   INTEGER NOT NULL,
            min_copper  INTEGER NOT NULL,
            total_qty   INTEGER NOT NULL,
            PRIMARY KEY (house_id, item_id, ts)
        );
        -- idx_ticks_lookup duplicated the primary key and doubled index size
        DROP INDEX IF EXISTS idx_ticks_lookup;
        -- Newest tick per item, so the API never scans the full history
        CREATE TABLE IF NOT EXISTS latest_ticks (
            house_id    INTEGER NOT NULL,
            item_id     INTEGER NOT NULL,
            ts          INTEGER NOT NULL,
            p5_copper   INTEGER NOT NULL,
            min_copper  INTEGER NOT NULL,
            total_qty   INTEGER NOT NULL,
            PRIMARY KEY (house_id, item_id)
        );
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
        CREATE TABLE IF NOT EXISTS http_sync_state (
            feed_key       TEXT PRIMARY KEY,
            etag           TEXT,
            last_modified  TEXT,
            last_check_ts  INTEGER DEFAULT 0,
            last_update_ts INTEGER DEFAULT 0
        );
    """)
    if conn.execute("SELECT 1 FROM latest_ticks LIMIT 1").fetchone() is None:
        # One-time backfill from existing history
        conn.execute("""
            INSERT OR REPLACE INTO latest_ticks (house_id, item_id, ts, p5_copper, min_copper, total_qty)
            SELECT t.house_id, t.item_id, t.ts, t.p5_copper, t.min_copper, t.total_qty
            FROM hourly_ticks t
            JOIN (SELECT house_id, item_id, MAX(ts) AS max_ts FROM hourly_ticks GROUP BY house_id, item_id) m
              ON t.house_id = m.house_id AND t.item_id = m.item_id AND t.ts = m.max_ts
        """)
    conn.commit()


def prune_old_ticks(conn: sqlite3.Connection, now_ts: int) -> int:
    """Delete raw ticks past the retention window, at most once per day."""
    row = conn.execute("SELECT last_update_ts FROM http_sync_state WHERE feed_key = 'prune:hourly_ticks'").fetchone()
    if row and row[0] and now_ts - int(row[0]) < 86400:
        return 0
    cur = conn.execute("DELETE FROM hourly_ticks WHERE ts < ?", (now_ts - TICK_RETENTION_DAYS * 86400,))
    conn.execute("""
        INSERT INTO http_sync_state (feed_key, last_check_ts, last_update_ts) VALUES ('prune:hourly_ticks', ?, ?)
        ON CONFLICT(feed_key) DO UPDATE SET last_check_ts = excluded.last_check_ts, last_update_ts = excluded.last_update_ts
    """, (now_ts, now_ts))
    conn.commit()
    conn.execute("PRAGMA optimize")
    return cur.rowcount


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


def get_sync_lm(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT last_modified FROM http_sync_state WHERE feed_key=?", (key,)).fetchone()
    return row[0] if row and row[0] else None


def save_sync_state(conn: sqlite3.Connection, key: str, lm: str | None, now_ts: int, updated: bool):
    conn.execute("""
        INSERT INTO http_sync_state (feed_key, last_modified, last_check_ts, last_update_ts)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(feed_key) DO UPDATE SET
            last_modified  = COALESCE(excluded.last_modified, http_sync_state.last_modified),
            last_check_ts  = excluded.last_check_ts,
            last_update_ts = CASE WHEN ? THEN excluded.last_update_ts ELSE http_sync_state.last_update_ts END
    """, (key, lm, now_ts, now_ts if updated else 0, 1 if updated else 0))


def bnet_get(session: requests.Session, url: str, headers: dict, ims: str | None = None) -> requests.Response:
    req_hdr = dict(headers)
    if ims:
        req_hdr["If-Modified-Since"] = ims
    for attempt in range(3):
        r = session.get(url, headers=req_hdr, timeout=45)
        if r.status_code == 429:
            wait = 2 * (attempt + 1)
            time.sleep(wait)
            continue
        return r
    return r


def collect_house(
    conn: sqlite3.Connection,
    session: requests.Session,
    region: str,
    token: str,
    house_id: int,
    force: bool = False,
) -> str:
    db_house_id = REGION_OFFSETS[region] + house_id
    headers = {"Authorization": f"Bearer {token}", "Accept-Encoding": "gzip"}
    ns = f"dynamic-forever-{region}"
    now = datetime.now(timezone.utc)
    ts = int(now.timestamp())

    reg_key = f"bnet:{db_house_id}:reg"
    com_key = f"bnet:{db_house_id}:com"
    reg_url = f"https://{region}.api.blizzard.com/data/wow/ruleset/1/auctions/{house_id}?namespace={ns}"
    com_url = f"https://{region}.api.blizzard.com/data/wow/ruleset/1/auctions/{house_id}/commodities?namespace={ns}"

    reg_ims = None if force else get_sync_lm(conn, reg_key)
    com_ims = None if force else get_sync_lm(conn, com_key)

    reg_r = bnet_get(session, reg_url, headers, reg_ims)
    if reg_r.status_code not in (200, 304):
        reg_r.raise_for_status()

    com_r = bnet_get(session, com_url, headers, com_ims)
    if com_r.status_code not in (200, 304, 404):
        com_r.raise_for_status()

    # If neither regular nor commodities changed, skip without writing
    if reg_r.status_code == 304 and com_r.status_code in (304, 404):
        save_sync_state(conn, reg_key, None, ts, False)
        save_sync_state(conn, com_key, None, ts, False)
        conn.commit()
        return "304"

    # If only one side changed, fetch sibling unconditionally so tick is complete
    if reg_r.status_code == 304:
        reg_r = bnet_get(session, reg_url, headers, None)
        reg_r.raise_for_status()
    if com_r.status_code == 304:
        com_r = bnet_get(session, com_url, headers, None)

    by_item: dict[int, list[tuple[int, int]]] = defaultdict(list)
    for a in reg_r.json().get("auctions", []):
        buyout = a.get("buyout")
        qty = a.get("quantity", 1)
        if buyout and buyout > 0 and qty > 0:
            by_item[a["item"]["id"]].append((buyout // qty, qty))

    if com_r.ok:
        for a in com_r.json().get("auctions", []):
            unit_price = a.get("unit_price")
            qty = a.get("quantity", 1)
            if unit_price and unit_price > 0 and qty > 0:
                by_item[a["item"]["id"]].append((unit_price, qty))

    if not by_item:
        save_sync_state(conn, reg_key, reg_r.headers.get("Last-Modified"), ts, False)
        conn.commit()
        return "empty"

    day_str = now.strftime("%Y-%m-%d")
    tick_rows = []
    for item_id, pairs in by_item.items():
        p5, mn, total_qty = compute_p5_price(pairs)
        tick_rows.append((db_house_id, item_id, ts, p5, mn, total_qty))

    conn.executemany("INSERT OR REPLACE INTO hourly_ticks VALUES (?, ?, ?, ?, ?, ?)", tick_rows)
    conn.executemany(
        "INSERT OR REPLACE INTO latest_ticks (house_id, item_id, ts, p5_copper, min_copper, total_qty) VALUES (?, ?, ?, ?, ?, ?)",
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

    save_sync_state(conn, reg_key, reg_r.headers.get("Last-Modified"), ts, True)
    if com_r.ok:
        save_sync_state(conn, com_key, com_r.headers.get("Last-Modified"), ts, True)
    conn.commit()
    print(f"[{now.isoformat()}] {region.upper()} House {house_id} (db={db_house_id}): saved {len(tick_rows):,} items")
    return "updated"


def main():
    load_env(ENV_PATH)
    parser = argparse.ArgumentParser()
    parser.add_argument("--force", action="store_true", help="Ignore If-Modified-Since cache")
    args = parser.parse_args()

    lock_f = open(LOCK_PATH, "w")
    try:
        fcntl.flock(lock_f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("collector already running; exiting")
        return

    cid = os.environ.get("BNET_CLIENT_ID")
    csec = os.environ.get("BNET_CLIENT_SECRET")
    if not cid or not csec:
        sys.exit("Missing BNET_CLIENT_ID or BNET_CLIENT_SECRET in .env")

    token = get_token(cid, csec)
    conn = sqlite3.connect(DB_PATH, timeout=30)
    init_db(conn)
    session = requests.Session()

    updated = skipped = errors = 0
    for reg, hids in REGION_HOUSES.items():
        for hid in hids:
            try:
                status = collect_house(conn, session, reg, token, hid, force=args.force)
                if status == "updated":
                    updated += 1
                else:
                    skipped += 1
            except Exception as e:
                errors += 1
                print(f"[ERROR] {reg.upper()} House {hid}: {e}")
            time.sleep(0.15)

    try:
        pruned = prune_old_ticks(conn, int(time.time()))
        if pruned:
            print(f"Pruned {pruned:,} hourly ticks older than {TICK_RETENTION_DAYS} days")
    except Exception as e:
        print(f"[ERROR] prune: {e}")
    conn.close()
    print(f"Collector summary: updated={updated}, unchanged_304={skipped}, errors={errors}")


if __name__ == "__main__":
    main()
