#!/usr/bin/env python3
"""Direct bare-metal TSM public CSV sync (4 regions daily + 24 realms ~3h)."""
import argparse
import csv
import fcntl
import io
import os
import sqlite3
import time
import requests

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "foreverticker.db")
LOCK_PATH = "/tmp/foreverticker-tsm.lock"
USER_AGENT = "ForeverTicker/1.0 (+https://foreverticker.com)"

REGION_COOLDOWN_SEC = 22 * 3600      # 22h guard -> 1 download per daily update
REALM_COOLDOWN_SEC = int(2.5 * 3600) # 2.5h guard -> 1 download per ~3h update

REGIONS = ["us", "eu", "kr", "tw"]
REGION_OFFSETS = {"us": 0, "eu": 10000, "kr": 20000, "tw": 30000}

HOUSE_SLUGS = {
    110: "pvp-alliance",
    111: "normal-alliance",
    113: "pvp-horde",
    114: "normal-horde",
    119: "roleplay-alliance",
    120: "roleplay-horde",
    123: "roleplay-pvp-alliance",
    124: "roleplay-pvp-horde",
}

REGION_HOUSES = {
    "us": [110, 111, 113, 114, 119, 120, 123, 124],
    "eu": [110, 111, 113, 114, 119, 120, 123, 124],
    "kr": [110, 111, 113, 114],
    "tw": [110, 111, 113, 114],
}


def parse_int(raw) -> int:
    s = str(raw or "").strip().replace(",", "")
    if not s:
        return 0
    try:
        return int(round(float(s)))
    except ValueError:
        return 0


def parse_float(raw) -> float:
    s = str(raw or "").strip().replace(",", "")
    if not s:
        return 0.0
    try:
        return float(s)
    except ValueError:
        return 0.0


def parse_sale_rate(raw) -> float:
    s = str(raw or "").strip().replace(",", "")
    if not s:
        return 0.0
    is_pct = s.endswith("%")
    s = s.rstrip("%").strip()
    try:
        val = float(s)
    except ValueError:
        return 0.0
    if is_pct or val > 1.0:
        val /= 100.0
    return round(max(0.0, min(1.0, val)), 4)


def init_and_migrate_db(conn: sqlite3.Connection):
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=30000")

    conn.execute("""
        CREATE TABLE IF NOT EXISTS http_sync_state (
            feed_key       TEXT PRIMARY KEY,
            etag           TEXT,
            last_modified  TEXT,
            last_check_ts  INTEGER DEFAULT 0,
            last_update_ts INTEGER DEFAULT 0
        )
    """)

    # Migrate legacy single-region tsm_region -> multi-region (region, item_id)
    cols = [r[1] for r in conn.execute("PRAGMA table_info(tsm_region)").fetchall()]
    if cols and "region" not in cols:
        conn.executescript("""
            BEGIN;
            CREATE TABLE tsm_region_new (
                region         TEXT NOT NULL DEFAULT 'us',
                item_id        INTEGER NOT NULL,
                name           TEXT,
                market_value   INTEGER DEFAULT 0,
                historical     INTEGER DEFAULT 0,
                avg_sale_price INTEGER DEFAULT 0,
                sale_rate      REAL DEFAULT 0.0,
                sold_per_day   REAL DEFAULT 0.0,
                updated_at     TEXT,
                PRIMARY KEY (region, item_id)
            );
            INSERT OR REPLACE INTO tsm_region_new
                (region, item_id, name, market_value, historical, avg_sale_price, sale_rate, sold_per_day, updated_at)
            SELECT 'us', item_id, name, market_value, historical, avg_sale_price, sale_rate, sold_per_day, updated_at
            FROM tsm_region;
            DROP TABLE tsm_region;
            ALTER TABLE tsm_region_new RENAME TO tsm_region;
            CREATE INDEX IF NOT EXISTS idx_tsm_region_name ON tsm_region (region, name COLLATE NOCASE);
            COMMIT;
        """)
    elif not cols:
        conn.executescript("""
            CREATE TABLE tsm_region (
                region         TEXT NOT NULL DEFAULT 'us',
                item_id        INTEGER NOT NULL,
                name           TEXT,
                market_value   INTEGER DEFAULT 0,
                historical     INTEGER DEFAULT 0,
                avg_sale_price INTEGER DEFAULT 0,
                sale_rate      REAL DEFAULT 0.0,
                sold_per_day   REAL DEFAULT 0.0,
                updated_at     TEXT,
                PRIMARY KEY (region, item_id)
            );
            CREATE INDEX IF NOT EXISTS idx_tsm_region_name ON tsm_region (region, name COLLATE NOCASE);
        """)

    conn.executescript("""
        CREATE TABLE IF NOT EXISTS tsm_realm (
            house_id       INTEGER NOT NULL,
            item_id        INTEGER NOT NULL,
            name           TEXT,
            market_value   INTEGER DEFAULT 0,
            min_buyout     INTEGER DEFAULT 0,
            recent         INTEGER DEFAULT 0,
            historical     INTEGER DEFAULT 0,
            updated_at     TEXT,
            PRIMARY KEY (house_id, item_id)
        );
        CREATE INDEX IF NOT EXISTS idx_tsm_realm_name ON tsm_realm (house_id, name COLLATE NOCASE);
    """)
    conn.commit()


def conditional_fetch(
    conn: sqlite3.Connection,
    session: requests.Session,
    feed_key: str,
    url: str,
    cooldown_sec: int,
    force: bool,
) -> tuple[str, str | None]:
    now_ts = int(time.time())
    row = conn.execute(
        "SELECT etag, last_modified, last_update_ts FROM http_sync_state WHERE feed_key=?",
        (feed_key,),
    ).fetchone()
    etag, lm, last_upd = (row[0], row[1], row[2] or 0) if row else (None, None, 0)

    if not force and last_upd and (now_ts - last_upd) < cooldown_sec:
        return "cooldown", None

    headers = {"User-Agent": USER_AGENT, "Accept-Encoding": "gzip"}
    if not force:
        if etag:
            headers["If-None-Match"] = etag
        if lm:
            headers["If-Modified-Since"] = lm

    r = session.get(url, headers=headers, timeout=45)
    if r.status_code == 304:
        conn.execute(
            "UPDATE http_sync_state SET last_check_ts=? WHERE feed_key=?",
            (now_ts, feed_key),
        )
        conn.commit()
        return "304", None

    r.raise_for_status()
    conn.execute("""
        INSERT INTO http_sync_state (feed_key, etag, last_modified, last_check_ts, last_update_ts)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(feed_key) DO UPDATE SET
            etag           = COALESCE(excluded.etag, http_sync_state.etag),
            last_modified  = COALESCE(excluded.last_modified, http_sync_state.last_modified),
            last_check_ts  = excluded.last_check_ts,
            last_update_ts = excluded.last_update_ts
    """, (feed_key, r.headers.get("ETag"), r.headers.get("Last-Modified"), now_ts, now_ts))
    return "200", r.text


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--force", action="store_true", help="Ignore cooldowns and ETag/IMS cache")
    args = parser.parse_args()

    lock_f = open(LOCK_PATH, "w")
    try:
        fcntl.flock(lock_f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("tsm sync already running; exiting")
        return

    conn = sqlite3.connect(DB_PATH, timeout=30)
    init_and_migrate_db(conn)
    session = requests.Session()

    # 1. TSM Region CSVs (4 regions, daily)
    reg_upd = reg_skip = 0
    for region in REGIONS:
        url = f"https://public-data.tradeskillmaster.com/forever/{region}/region/items.csv"
        try:
            status, text = conditional_fetch(conn, session, f"tsm:region:{region}", url, REGION_COOLDOWN_SEC, args.force)
            if status != "200" or not text:
                reg_skip += 1
                continue
            batch = []
            for row in csv.DictReader(io.StringIO(text)):
                iid = parse_int(row.get("itemId"))
                if iid <= 0:
                    continue
                batch.append((
                    region,
                    iid,
                    (row.get("name") or "").strip(),
                    parse_int(row.get("marketValue")),
                    parse_int(row.get("historical")),
                    parse_int(row.get("avgSalePrice")),
                    parse_sale_rate(row.get("saleRate")),
                    round(parse_float(row.get("soldPerDay")), 2),
                    (row.get("updatedAt") or "").strip(),
                ))
            conn.executemany(
                """INSERT OR REPLACE INTO tsm_region
                   (region, item_id, name, market_value, historical, avg_sale_price, sale_rate, sold_per_day, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                batch,
            )
            conn.commit()
            reg_upd += 1
            print(f"[TSM Region {region.upper()}] synced {len(batch):,} items")
        except Exception as e:
            print(f"[ERROR] TSM Region {region.upper()}: {e}")
        time.sleep(0.25)

    # 2. TSM Realm CSVs (24 houses, ~3h)
    rlm_upd = rlm_skip = 0
    for region, hids in REGION_HOUSES.items():
        offset = REGION_OFFSETS[region]
        for hid in hids:
            db_hid = offset + hid
            slug = HOUSE_SLUGS[hid]
            url = f"https://public-data.tradeskillmaster.com/forever/{region}/realm/{slug}/items.csv"
            try:
                status, text = conditional_fetch(conn, session, f"tsm:realm:{db_hid}", url, REALM_COOLDOWN_SEC, args.force)
                if status != "200" or not text:
                    rlm_skip += 1
                    continue
                batch = []
                for row in csv.DictReader(io.StringIO(text)):
                    iid = parse_int(row.get("itemId"))
                    if iid <= 0:
                        continue
                    batch.append((
                        db_hid,
                        iid,
                        (row.get("name") or "").strip(),
                        parse_int(row.get("marketValue")),
                        parse_int(row.get("minBuyout")),
                        parse_int(row.get("recent")),
                        parse_int(row.get("historical")),
                        (row.get("updatedAt") or "").strip(),
                    ))
                conn.executemany(
                    """INSERT OR REPLACE INTO tsm_realm
                       (house_id, item_id, name, market_value, min_buyout, recent, historical, updated_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    batch,
                )
                conn.commit()
                rlm_upd += 1
                print(f"[TSM Realm {region.upper()} {slug} (db={db_hid})] synced {len(batch):,} items")
            except Exception as e:
                print(f"[ERROR] TSM Realm {region.upper()} {slug} (db={db_hid}): {e}")
            time.sleep(0.25)

    conn.close()
    print(f"TSM summary: regions_updated={reg_upd}/{len(REGIONS)} (skipped={reg_skip}), realms_updated={rlm_upd}/24 (skipped={rlm_skip})")


if __name__ == "__main__":
    main()
