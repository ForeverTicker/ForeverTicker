"""The Floor's live layer end to end against a real database (sql/schema.sql): a scan filed by
floor_ingest becomes live prices only when it is a trusted full scan newer than Blizzard's
snapshot; big moves need a second player; Blizzard's next snapshot grades the scan, moves trust
and removes caught-up live rows. Skipped unless FT_TEST_DSN points at a throwaway database."""
import datetime as dt
import json
import os
import sys
import uuid

import pytest

DSN = os.environ.get("FT_TEST_DSN")
if not DSN:
    pytest.skip("FT_TEST_DSN not set", allow_module_level=True)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "web"))
sys.path.insert(0, os.path.join(ROOT, "server"))
import psycopg  # noqa: E402
import floor_ingest as I  # noqa: E402

H = 113
ITEMS = list(range(5001, 5061))            # 60 items on the realm
A, B, C = (str(uuid.UUID(int=i, version=4)) for i in (1, 2, 3))


@pytest.fixture
def conn():
    with psycopg.connect(DSN) as c:
        c.execute("TRUNCATE calc.live_price, crowd.scan_check, crowd.upload, crowd.install, crowd.inbox, "
                  "market.price_latest, market.snapshot CASCADE")
        c.execute("DELETE FROM crowd.scan_item")
        c.execute("INSERT INTO game.house (house_id, region, ruleset, faction) VALUES (113, 'us', 'PvP', 'Horde') "
                  "ON CONFLICT DO NOTHING")
        for i in ITEMS:
            c.execute("INSERT INTO game.item (item_id, name, in_forever) VALUES (%s, %s, true) ON CONFLICT DO NOTHING",
                      (i, f"Item {i}"))
        yield c
        c.rollback()


def snapshot(c, taken, prices):
    c.execute("INSERT INTO market.snapshot (house_id, taken_at, auctions, items) VALUES (%s, %s, 100, %s)",
              (H, taken, len(prices)))
    for i, p5 in prices.items():
        c.execute("""INSERT INTO market.price_latest (house_id, item_id, min_c, p5_c, qty, seen_at, source)
                     VALUES (%s, %s, %s, %s, 10, %s, 'blizzard')
                     ON CONFLICT (house_id, item_id) DO UPDATE SET min_c = EXCLUDED.min_c, p5_c = EXCLUDED.p5_c,
                         seen_at = EXCLUDED.seen_at""", (H, i, p5 - 5, p5, taken))


def scan(c, install, at, prices, now):
    payload = {"v": 1, "install": install, "house": H, "app": "2.3.0",
               "scans": [{"at": int(at.timestamp()), "items": [[i, p - 5, p, 10] for i, p in prices.items()]}]}
    row = (0, install, H, "2.3.0", json.dumps(payload))
    resolve = I.Resolver(c)
    return I.file_one(c, row, resolve, set(ITEMS), now)


def live(c):
    return {i: (p5, n) for i, p5, n in c.execute("SELECT item_id, p5_c, installs FROM calc.live_price WHERE house_id = %s", (H,))}


def test_trusted_scan_goes_live_big_moves_need_two_and_blizzard_grades_it(conn):
    t0 = dt.datetime.now(dt.timezone.utc).replace(microsecond=0) - dt.timedelta(minutes=50)
    base = {i: 10000 for i in ITEMS}
    snapshot(conn, t0, base)
    now = int((t0 + dt.timedelta(minutes=40)).timestamp())

    # A: full scan 20 minutes after Blizzard; 5001 up 20%, 5002 doubled, the rest unchanged
    seen = {**base, 5001: 12000, 5002: 20000}
    scan(conn, A, t0 + dt.timedelta(minutes=20), seen, now)
    chk = conn.execute("SELECT trusted, coverage, agree, live_items FROM crowd.scan_check").fetchone()
    assert chk[0] and chk[1] == 1.0 and chk[2] > 0.9 and chk[3] == 1
    assert live(conn) == {5001: (12000, 1)}                 # the doubling needs a second player

    # B, 10 minutes later, sees the doubling too: now it's backed by two players
    scan(conn, B, t0 + dt.timedelta(minutes=30), {**base, 5002: 21000}, now)
    assert live(conn)[5002] == (21000, 2)
    assert 5001 not in live(conn)                           # B's full scan found 5001 back at Blizzard's price

    # C: a partial scan (10 items) can't go live, however recent
    scan(conn, C, t0 + dt.timedelta(minutes=35), {i: 15000 for i in ITEMS[:10]}, now)
    assert conn.execute("SELECT trusted FROM crowd.scan_check WHERE install_id = %s", (C,)).fetchone()[0] is False
    assert all(p5 != 15000 for p5, _ in live(conn).values())

    # Blizzard's next snapshot: 5002 really did double; A's and B's scans get graded
    snapshot(conn, t0 + dt.timedelta(minutes=60), {**base, 5002: 20500})
    assert I.grade_scans(conn) == 3
    g = conn.execute("SELECT graded, within10, closer FROM crowd.scan_check WHERE install_id = %s", (B,)).fetchone()
    assert g == (1, 1, 1)
    # too few graded items to move trust yet
    assert conn.execute("SELECT trust FROM crowd.install WHERE install_id = %s", (B,)).fetchone()[0] == 0.5
    # live rows older than Blizzard's new snapshot are gone
    assert I.expire_live(conn) == 1 and live(conn) == {}


def test_stale_or_disagreeing_scans_never_go_live(conn):
    t0 = dt.datetime.now(dt.timezone.utc).replace(microsecond=0) - dt.timedelta(minutes=20)
    base = {i: 10000 for i in ITEMS}
    snapshot(conn, t0, base)
    now = int(dt.datetime.now(dt.timezone.utc).timestamp())
    # older than Blizzard's snapshot: recorded, not live
    scan(conn, A, t0 - dt.timedelta(minutes=5), {**base, 5001: 11000}, now)
    assert live(conn) == {}
    # a full scan that disagrees with Blizzard on most items: not trusted
    scan(conn, B, t0 + dt.timedelta(minutes=5), {i: 30000 for i in ITEMS}, now)
    assert conn.execute("SELECT trusted FROM crowd.scan_check WHERE install_id = %s", (B,)).fetchone()[0] is False
    assert live(conn) == {}
    # a blocked-low-trust install: not live
    conn.execute("UPDATE crowd.install SET trust = 0.2 WHERE install_id = %s", (A,))
    scan(conn, A, t0 + dt.timedelta(minutes=6), {**base, 5001: 11000}, now)
    assert live(conn) == {}
