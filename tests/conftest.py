import os
import sqlite3
import sys
import tempfile
import time

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:
    import fastapi  # noqa: F401
    REAL_FASTAPI = True
except ImportError:
    import _fastapi_stub
    _fastapi_stub.install()
    REAL_FASTAPI = False

_tmpdir = tempfile.mkdtemp(prefix="ft-test-")
DB = os.path.join(_tmpdir, "test.db")
os.environ["FT_DB_PATH"] = DB
os.environ["STATS_SALT"] = "test-salt"
os.environ["CROWD_MIN_CONTRIBUTORS"] = "2"
for k in ("BNET_CLIENT_ID", "BNET_CLIENT_SECRET", "BLIZZARD_CLIENT_ID", "BLIZZARD_CLIENT_SECRET"):
    os.environ[k] = ""

NOW = int(time.time())
HOUSE = 110


def _seed(conn):
    import collector
    collector.init_db(conn)
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS items (item_id INTEGER PRIMARY KEY, name TEXT, icon_url TEXT, meta_json TEXT);
        CREATE TABLE IF NOT EXISTS vendor_prices (name TEXT PRIMARY KEY COLLATE NOCASE, price_copper INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS recipes (name TEXT NOT NULL, profession TEXT NOT NULL, category TEXT, skill INTEGER,
            item_id INTEGER, yield_qty INTEGER DEFAULT 1, reagents_json TEXT NOT NULL, role_note TEXT, PRIMARY KEY (name, profession));
        CREATE TABLE IF NOT EXISTS enchants (name TEXT, slot TEXT, skill INTEGER, reagents_json TEXT, note TEXT);
        CREATE TABLE IF NOT EXISTS tsm_realm (house_id INTEGER, item_id INTEGER, name TEXT, market_value INTEGER,
            min_buyout INTEGER, historical INTEGER, updated_at TEXT, PRIMARY KEY (house_id, item_id));
        CREATE TABLE IF NOT EXISTS tsm_region (region TEXT NOT NULL DEFAULT 'us', item_id INTEGER NOT NULL, name TEXT,
            market_value INTEGER DEFAULT 0, historical INTEGER DEFAULT 0, avg_sale_price INTEGER DEFAULT 0,
            sale_rate REAL DEFAULT 0.0, sold_per_day REAL DEFAULT 0.0, updated_at TEXT, PRIMARY KEY (region, item_id));
        CREATE TABLE IF NOT EXISTS master_recipes (recipe_id INTEGER PRIMARY KEY, name TEXT, profession TEXT, category TEXT,
            learn_skill INTEGER, yellow_skill INTEGER, green_skill INTEGER, gray_skill INTEGER, output_item_id INTEGER,
            yield_qty INTEGER, source_type TEXT, patch_tag TEXT, reagents_json TEXT);
    """)
    conn.executemany("INSERT INTO items (item_id, name) VALUES (?, ?)", [
        (1, "Linen Cloth"), (2, "Bolt of Linen Cloth"), (3, "Coarse Thread"), (4, "Healing Potion"),
        (5, "Peacebloom"), (6, "Empty Vial"), (7, "Strange Dust"),
    ])
    conn.execute("INSERT INTO vendor_prices VALUES ('Coarse Thread', 10)")
    conn.execute("INSERT INTO vendor_prices VALUES ('Empty Vial', 50)")
    # live AH ticks: linen 100c, bolt 500c, thread 8c (cheaper than vendor 10c), potion 2000c
    rows = [(HOUSE, 1, NOW, 100, 90, 500), (HOUSE, 2, NOW, 500, 450, 50), (HOUSE, 3, NOW, 8, 8, 20),
            (HOUSE, 4, NOW, 2000, 1900, 30), (HOUSE, 4, NOW - 3600, 1800, 1700, 30)]
    conn.executemany("INSERT INTO hourly_ticks VALUES (?, ?, ?, ?, ?, ?)", rows)
    conn.executemany("INSERT OR REPLACE INTO latest_ticks VALUES (?, ?, ?, ?, ?, ?)",
                     [(h, i, t, p, m, q) for (h, i, t, p, m, q) in rows if t == NOW])
    # Peacebloom: no live price, only TSM region
    conn.execute("INSERT INTO tsm_region (region, item_id, name, market_value, updated_at) VALUES ('us', 5, 'Peacebloom', 300, '2026-12-01')")
    conn.executemany("INSERT INTO recipes (name, profession, category, skill, item_id, yield_qty, reagents_json) VALUES (?, ?, ?, ?, ?, ?, ?)", [
        ("Bolt of Linen Cloth", "Tailoring", "Cloth", 1, 2, 1, '[{"qty": 2, "name": "Linen Cloth"}]'),
        ("Healing Potion", "Alchemy", "Potion", 55, 4, 2,
         '[{"qty": 1, "name": "Peacebloom"}, {"qty": 1, "name": "Empty Vial"}, {"qty": 1, "name": "Coarse Thread"}]'),
    ])
    conn.execute("INSERT INTO enchants VALUES ('Enchant Bracer - Minor Health', 'Bracer', 1, '[{\"qty\": 1, \"name\": \"Strange Dust\"}]', '')")
    conn.commit()


_conn = sqlite3.connect(DB)
_seed(_conn)
_conn.close()


@pytest.fixture
def db():
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    yield conn
    conn.close()
