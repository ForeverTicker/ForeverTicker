import re
import time
from types import SimpleNamespace

import pytest

from conftest import HOUSE, NOW


def _route(path, method="POST"):
    import api
    routes = api.app.routes
    if isinstance(routes, dict):  # test stub
        return routes[(method, path)]
    for r in routes:
        if getattr(r, "path", None) == path and method in getattr(r, "methods", set()):
            return r.endpoint
    raise KeyError(path)


def _req(host="127.0.0.1", headers=None):
    return SimpleNamespace(client=SimpleNamespace(host=host), headers=headers or {}, method="GET")


# ---------------------------------------------------------------- pricing
def test_unlimited_vendor_staple_ignores_a_cheaper_ah(db):
    """Thread, dye, vials and the like can't run out, so the vendor price is the cost.

    A few listed a copper under vendor doesn't make hundreds of them an auction
    purchase: that is what put Tailoring 1-300 at 721g of mostly thread.
    """
    import pricing
    book = pricing.load_price_book(db, HOUSE)
    # Coarse Thread: vendor 10c, AH 8c with 20 listed -> vendor still wins
    assert book.reagent_unit(3, "Coarse Thread") == (10, pricing.SRC_VENDOR_UNVERIFIED)
    assert book.is_unlimited(3, "Coarse Thread")
    # Seen at a real Forever vendor: same rule, better label
    book.vendor_ids[3] = 9
    assert book.reagent_unit(3, "Coarse Thread") == (9, pricing.SRC_VENDOR)


def test_reagent_prefers_cheaper_of_vendor_and_ah(db):
    import pricing
    book = pricing.load_price_book(db, HOUSE)
    # Empty Vial: only on the old vendor name list -> unverified until seen at a Forever vendor
    assert book.reagent_unit(6, "Empty Vial") == (50, pricing.SRC_VENDOR_UNVERIFIED)
    book.vendor_ids[6] = 45   # seen at a WoW Forever vendor
    assert book.reagent_unit(6, "Empty Vial") == (45, pricing.SRC_VENDOR)
    # Peacebloom: no live price -> TSM region fallback
    assert book.reagent_unit(5, "Peacebloom") == (300, pricing.SRC_TSM_REGION)
    # A vendor item that is NOT an unlimited staple still loses to a cheaper AH:
    # you can clear a limited vendor out, so the market has to be compared.
    db.execute("INSERT INTO items (item_id, name) VALUES (99, 'Elemental Flux')")
    db.execute("INSERT INTO vendor_prices VALUES ('Elemental Flux', 400)")
    db.execute("INSERT OR REPLACE INTO latest_ticks VALUES (?, 99, ?, 250, 240, 5)", (HOUSE, NOW))
    book = pricing.load_price_book(db, HOUSE)
    assert not book.is_unlimited(99, "Elemental Flux")
    assert book.reagent_unit(99, "Elemental Flux") == (250, pricing.SRC_LIVE)


def test_cost_recipe_yield_math(db):
    import pricing
    book = pricing.load_price_book(db, HOUSE)
    rec = db.execute("SELECT * FROM recipes WHERE name = 'Healing Potion'").fetchone()
    ev = pricing.cost_recipe(rec, book)
    # batch = Peacebloom 300 + Empty Vial 50 + Coarse Thread 10 (vendor, unlimited) = 360 for 2
    assert ev["batch_cost_c"] == 360
    assert ev["craft_cost_c"] == 180
    assert ev["sell_price_c"] == 2000
    assert ev["net_profit_c"] == 1900 - 180
    assert ev["batch_profit_c"] == round(2000 * 2 * 0.95) - 360
    assert ev["status"] == "TIGHT"  # profit < 1g
    assert not ev["missing_price"]


def test_cost_recipe_missing_price(db):
    import pricing
    book = pricing.load_price_book(db, HOUSE)
    ev = pricing.cost_recipe({"name": "X", "item_id": 4, "yield_qty": 1,
                              "reagents_json": '[{"qty": 1, "name": "Unobtainium"}]'}, book)
    assert ev["status"] == "NO DATA" and ev["missing_price"]


# ---------------------------------------------------------------- client IP
def test_client_ip_ignores_spoofed_headers_from_remote_peer():
    from netutil import client_ip
    assert client_ip(_req("203.0.113.5", {"cf-connecting-ip": "1.2.3.4", "x-forwarded-for": "5.6.7.8"})) == "203.0.113.5"
    assert client_ip(_req("127.0.0.1", {"cf-connecting-ip": "1.2.3.4"})) == "1.2.3.4"
    assert client_ip(_req("127.0.0.1", {"x-forwarded-for": "5.6.7.8"})) == "127.0.0.1"


# ---------------------------------------------------------------- crowd
def test_crowd_upload_accepts_companion_8_field_trades(db):
    import crowd
    upload = _route("/api/crowd/upload")
    payload = crowd.CrowdUploadPayload(
        house_id=HOUSE, scan_ts=NOW,
        scans=[[1, 95, 100, 40]],
        trades=[[NOW - 60, "sell", 1, 5, 100, 500, 25, 475]],  # exactly what BuildUploadJson sends
    )
    res = upload(payload, _req("127.0.0.1", {"cf-connecting-ip": "198.51.100.1"}))
    assert res["trades_accepted"] == 1
    assert res["scans_accepted"] == 1


def test_crowd_rejects_unknown_house():
    import crowd
    from fastapi import HTTPException
    upload = _route("/api/crowd/upload")
    with pytest.raises(HTTPException) as e:
        upload(crowd.CrowdUploadPayload(house_id=999), _req())
    assert e.value.status_code == 400


def test_crowd_outlier_clamped_against_live_price(db):
    import crowd
    # live AH p5 for item 1 is 100c; a 10,000c upload must be ignored
    db.execute("DELETE FROM crowd_scans WHERE item_id = 1")
    db.executemany(
        "INSERT INTO crowd_scans (house_id, item_id, min_c, p5_c, qty, scanned_at, received_at, contrib_hash) VALUES (?, 1, ?, ?, 10, ?, ?, ?)",
        [(HOUSE, 95, 100, NOW, NOW, "a"), (HOUSE, 9000, 10000, NOW, NOW, "evil"), (HOUSE, 98, 104, NOW, NOW, "b")],
    )
    db.commit()
    crowd.recompute_crowd_rollups(db, HOUSE, {1})
    row = db.execute("SELECT avg_24h_c, contributors_24h FROM crowd_item_stats WHERE house_id = ? AND item_id = 1", (HOUSE,)).fetchone()
    assert row["avg_24h_c"] in (100, 102, 104)
    assert row["contributors_24h"] == 2


# ---------------------------------------------------------------- Data.lua
def test_data_lua_layout(db):
    import api
    txt = api._build_data_lua(db, HOUSE)
    assert txt.startswith("-- ForeverTicker market data")
    # keyed item rows, as Core.lua reads row.p5 / row.rm_mv
    assert re.search(r"\[4\] = \{ min=1900, p5=2000, qty=30,", txt)
    # craft row for Healing Potion: batch cost 360, yield 2, not partial
    assert re.search(r"\[4\] = \{360,\d+,\d+,2,0,0\},", txt)
    # craft_reagents use resolved item ids; Coarse Thread at its vendor price, not the AH's 8c,
    # so the in-game Shift tooltip quotes what the material actually costs to buy
    assert "{3,1,10}" in txt
    assert txt.count("{") == txt.count("}")


def test_data_lua_avg7_and_de_bands(db):
    import api
    import disenchant
    txt = api._build_data_lua(db, HOUSE)
    # 7-day average of item 4's ticks (2000 now, 1800 an hour ago)
    assert re.search(r"\[4\] = \{ min=1900, p5=2000, [^}]*a7=1900 \},", txt)
    block = txt.split("de_bands = {", 1)[1].split("\n  },", 1)[0]
    for kind, bands in disenchant.KINDS.items():
        row = re.search(kind + r" = \{ (.*) \},", block).group(1)
        cells = re.findall(r"\{(\d+),(\d+),(\d+),([01])\}", row)
        assert len(cells) == len(bands)
        assert [(int(a), int(b)) for a, b, _c, _d in cells] == [(lo, hi) for lo, hi, _o in bands]
    assert txt.count("{") == txt.count("}")


def test_data_lua_crowd_requires_min_contributors(db):
    import api
    import crowd
    db.execute("DELETE FROM crowd_scans WHERE item_id = 2")
    db.execute(
        "INSERT INTO crowd_scans (house_id, item_id, min_c, p5_c, qty, scanned_at, received_at, contrib_hash) VALUES (?, 2, 480, 500, 5, ?, ?, 'solo')",
        (HOUSE, NOW, NOW),
    )
    db.commit()
    crowd.recompute_crowd_rollups(db, HOUSE, {1, 2})
    txt = api._build_data_lua(db, HOUSE)
    crowd_block = txt.split("crowd = {", 1)[1].split("},\n  de_bands", 1)[0]
    assert "[1] = {" in crowd_block      # two contributors
    assert "[2] = {" not in crowd_block  # only one contributor
    row = re.search(r"\[1\] = \{ ([\d,]+) \}", crowd_block).group(1).split(",")
    assert len(row) == 10  # cp5, cmn, cqty, c24, c3, c7, c30, csold7, csoldAvg, cts


def test_addon_lua_etag_304(db):
    import api
    req = SimpleNamespace(headers={}, client=SimpleNamespace(host="127.0.0.1"))
    r1 = api.api_addon_lua(HOUSE, req)
    etag = r1.headers["ETag"]
    r2 = api.api_addon_lua(HOUSE, SimpleNamespace(headers={"if-none-match": etag}, client=req.client))
    assert r2.status_code == 304


# ---------------------------------------------------------------- endpoints
def test_addon_info_has_keys_frontend_reads():
    import api
    info = api.api_addon_info()
    for k in ("version", "interface", "addon_version", "companion_version", "exe_url"):
        assert k in info
    assert info["exe_url"].startswith("https://github.com/ForeverTicker/ForeverTicker/releases/")


def test_exe_download_redirects_to_github():
    import api
    r = api.api_addon_download("ForeverTicker.exe")
    assert r.status_code == 302 and "github.com" in r.headers["location"]


def test_ticker_404_before_blizzard_lookup(monkeypatch):
    import api
    from fastapi import HTTPException

    def boom(*a, **k):
        raise AssertionError("Blizzard API must not be called for items without data")

    monkeypatch.setattr(api, "get_item_details", boom)
    with pytest.raises(HTTPException) as e:
        api.get_ticker(HOUSE, 999999, 14)
    assert e.value.status_code == 404


def test_ticker_and_crafts_agree_with_addon(db, monkeypatch):
    import api
    monkeypatch.setattr(api, "get_item_details", lambda conn, iid: {"name": "Healing Potion", "icon_url": None})
    t = api.get_ticker(HOUSE, 4, 14)
    assert t["this_recipe"]["batch_cost_c"] == 360
    crafts = api.list_crafts(HOUSE, "All")
    pot = next(c for c in crafts if c["name"] == "Healing Potion")
    assert pot["craft_cost_c"] == 180


def test_items_lookup():
    import api
    res = api.lookup_items("peacebloom")
    assert res and res[0]["item_id"] == 5


def test_search_escapes_like_wildcards():
    import api
    assert api.search_items("%%", HOUSE) == []


def test_enchants_use_fallbacks():
    import api
    res = api.list_enchants(HOUSE, False)
    assert res[0]["missing_price"] is True  # no price anywhere for Strange Dust


# ---------------------------------------------------------------- collector
def test_compute_p5_price():
    import collector
    p5, mn, qty = collector.compute_p5_price([(300, 10), (100, 1), (200, 89)])
    assert (mn, qty) == (100, 100)
    assert p5 == 200  # 5th unit falls in the 200c listing


def test_prune_old_ticks(db):
    import collector
    db.execute("INSERT INTO hourly_ticks VALUES (?, 99, ?, 1, 1, 1)", (HOUSE, NOW - 400 * 86400))
    db.execute("DELETE FROM http_sync_state WHERE feed_key = 'prune:hourly_ticks'")
    db.commit()
    assert collector.prune_old_ticks(db, int(time.time())) >= 1
    assert collector.prune_old_ticks(db, int(time.time())) == 0  # once per day


def test_crowd_upload_disenchant_results(db):
    import crowd
    import disenchant
    upload = _route("/api/crowd/upload")
    mat = sorted(disenchant.ALL_MAT_IDS)[0]
    payload = crowd.CrowdUploadPayload(
        house_id=HOUSE,
        # second row: unknown material (could be Forever-only); stored, counted later only if Forever
        # classes it as an enchanting material; third row: malformed quantity, dropped at upload
        disenchants=[[NOW - 30, 4, mat, 2], [NOW - 20, 4, 999999, 1], [NOW - 10, 4, mat, 99]],
    )
    res = upload(payload, _req("127.0.0.1", {"cf-connecting-ip": "198.51.100.9"}))
    assert res["disenchants_accepted"] == 2
    assert db.execute("SELECT COUNT(*) FROM crowd_de_events WHERE src_item_id = 4").fetchone()[0] == 2


def test_disenchant_endpoints():
    import api
    assert api.get_disenchant_table()
    assert api.get_disenchant_observed() is not None


def test_recipes_hidden_when_not_in_forever(db):
    import api
    db.execute("INSERT OR REPLACE INTO items (item_id, name, meta_json) VALUES (900, 'SoD Rune', '{\"src\": \"forever_404\"}')")
    db.execute("INSERT OR REPLACE INTO recipes (name, profession, category, skill, item_id, yield_qty, reagents_json) "
               "VALUES ('SoD Thing', 'Tailoring', 'SOD', 1, 2, 1, '[{\"qty\": 1, \"name\": \"SoD Rune\"}]')")
    db.commit()
    api._cache.clear()
    names = {c["name"] for c in api.list_crafts(HOUSE, "All")}
    assert "SoD Thing" not in names and "Healing Potion" in names
    db.execute("DELETE FROM recipes WHERE name = 'SoD Thing'")
    db.execute("DELETE FROM items WHERE item_id = 900")
    db.commit()
    api._cache.clear()


def test_addon_lua_gzip():
    import gzip
    import api
    req = SimpleNamespace(headers={"accept-encoding": "gzip, deflate"}, client=SimpleNamespace(host="127.0.0.1"))
    r = api.api_addon_lua(HOUSE, req)
    assert r.headers["Content-Encoding"] == "gzip"
    assert gzip.decompress(r.body).startswith(b"-- ForeverTicker market data")
def test_csp_has_no_unsafe_inline_and_html_pages_are_split():
    import re
    from pathlib import Path
    import api

    assert "'unsafe-inline'" not in api.CSP
    assert "script-src 'self'" in api.CSP
    assert "style-src 'self'" in api.CSP

    static_dir = Path(api.STATIC_DIR)
    for asset in ("styles.css", "app.js", "legal.css", "transparency.css"):
        assert (static_dir / asset).is_file(), f"Missing static/{asset}"

    for page in ("index.html", "legal.html"):
        txt = (static_dir / page).read_text(encoding="utf-8")
        assert not re.search(r"<style\b", txt, re.I), f"Inline <style> in {page}"
        assert not re.search(r'\bstyle\s*=', txt, re.I), f"Inline style= in {page}"
        assert not re.search(r'\bon[a-z]+\s*=', txt, re.I), f"Inline on*= in {page}"
        for m in re.finditer(r"<script\b([^>]*)>(.*?)</script>", txt, re.I | re.S):
            assert re.search(r'\bsrc\s*=', m.group(1), re.I), f"Inline <script> in {page}"
            assert not m.group(2).strip(), f"Non-empty <script> body in {page}"

    app_js = (static_dir / "app.js").read_text(encoding="utf-8")
    assert not re.search(r'\bstyle\s*=', app_js, re.I), "Inline style= template in app.js"
    assert not re.search(r'(?<!\.)\bon[a-z]+\s*=\s*["\']', app_js, re.I), "Inline HTML event in app.js"
def test_sod_exclusion_and_placeholder_skills_cleanup():
    import json
    import sqlite3
    from forever_data import forever_recipe_filter
    from sync_forever_catalog import rebuild_recipes_from_master, sync_enchant_list
    import leveling

    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript("""
        CREATE TABLE items (item_id INTEGER PRIMARY KEY, name TEXT, meta_json TEXT);
        CREATE TABLE vendor_prices (name TEXT PRIMARY KEY, price_copper INTEGER);
        CREATE TABLE latest_ticks (house_id INTEGER, item_id INTEGER, min_buyout INTEGER, market_price INTEGER, quantity INTEGER, ts INTEGER);
        CREATE TABLE hourly_ticks (house_id INTEGER, item_id INTEGER, p5_copper INTEGER, min_copper INTEGER, total_qty INTEGER, ts INTEGER);
        CREATE TABLE daily_ohlc (house_id INTEGER, item_id INTEGER, day TEXT, close_c INTEGER);
        CREATE TABLE tsm_realm (house_id INTEGER, item_id INTEGER, market_value INTEGER, min_buyout INTEGER, historical INTEGER, num_auctions INTEGER, updated_at INTEGER);
        CREATE TABLE tsm_region (region TEXT, item_id INTEGER, market_value INTEGER, historical INTEGER, avg_sale_price INTEGER, sale_rate REAL, sold_per_day REAL, updated_at INTEGER);
        CREATE TABLE master_recipes (
            recipe_id INTEGER PRIMARY KEY, name TEXT NOT NULL, profession TEXT NOT NULL,
            category TEXT DEFAULT 'Craft', learn_skill INTEGER NOT NULL DEFAULT 1,
            yellow_skill INTEGER NOT NULL DEFAULT 1, green_skill INTEGER NOT NULL DEFAULT 1,
            gray_skill INTEGER NOT NULL DEFAULT 1, output_item_id INTEGER,
            yield_qty INTEGER NOT NULL DEFAULT 1, source_type TEXT DEFAULT 'blizz_api',
            patch_tag TEXT DEFAULT 'static-forever-us', reagents_json TEXT NOT NULL
        );
        CREATE TABLE recipes (
            name TEXT NOT NULL, profession TEXT NOT NULL, category TEXT, skill INTEGER,
            item_id INTEGER, yield_qty INTEGER DEFAULT 1, reagents_json TEXT NOT NULL,
            role_note TEXT, PRIMARY KEY (name, profession)
        );
        CREATE TABLE enchants (name TEXT PRIMARY KEY, slot TEXT, skill INTEGER, reagents_json TEXT, note TEXT);
    """)

    classic_elixir_regs = json.dumps([{"qty": 4, "name": "Kingsblood", "item_id": 3356}])
    sod_elixir_regs = json.dumps([{"qty": 1, "name": "Goldthorn", "item_id": 3821}])
    classic_ench_regs = json.dumps([{"qty": 1, "name": "Vision Dust", "item_id": 11137}])
    sod_ench_regs = json.dumps([{"qty": 2, "name": "Nexus Crystal", "item_id": 20725}])
    legit_lvl1_regs = json.dumps([{"qty": 1, "name": "Rough Stone", "item_id": 2835}])

    conn.executemany(
        """INSERT INTO master_recipes (recipe_id, name, profession, category, learn_skill, yellow_skill,
               green_skill, gray_skill, output_item_id, yield_qty, reagents_json)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)""",
        [
            (50023, "Lesser Arcane Elixir", "Alchemy", "SEASON OF DISCOVERY", 1, 1, 1, 1, 217398, sod_elixir_regs),
            (54549, "Lesser Arcane Elixir", "Alchemy", "Elixirs", 1, 1, 1, 1, 250342, classic_elixir_regs),
            (49969, "Greater Mystic Wand", "Enchanting", "SEASON OF DISCOVERY", 175, 190, 200, 215, 217287, sod_ench_regs),
            (8002, "Greater Mystic Wand", "Enchanting", "Wands", 175, 190, 200, 215, 217287, classic_ench_regs),
            (51763, "Enchant Bracer - Agility", "Enchanting", "SEASON OF DISCOVERY", 1, 1, 1, 1, None, sod_ench_regs),
            (54414, "Enchant Bracer - Agility", "Enchanting", "Bracer Enchants", 1, 1, 1, 1, None, classic_ench_regs),
            (1631, "Rough Sharpening Stone", "Blacksmithing", "Weapon Stones", 1, 20, 35, 50, 2862, legit_lvl1_regs),
            (99999, "Placeholder Blade", "Blacksmithing", "Swords", 1, 1, 1, 1, 9999, legit_lvl1_regs),
        ],
    )
    conn.execute("INSERT INTO enchants VALUES ('Enchant Bracer - Agility', 'Bracer', 200, ?, '')", (sod_ench_regs,))
    conn.execute("INSERT INTO items VALUES (2835, 'Rough Stone', NULL), (2862, 'Rough Sharpening Stone', NULL)")
    conn.execute("INSERT INTO vendor_prices VALUES ('Rough Stone', 5)")

    keep = forever_recipe_filter(conn)
    assert not keep({"category": "SEASON OF DISCOVERY", "output_item_id": 217287, "reagents_json": "[]"})
    assert keep({"category": "Wands", "output_item_id": 217287, "reagents_json": "[]"})

    kept, _ = rebuild_recipes_from_master(conn)
    assert kept == 5
    by_name = {r["name"]: dict(r) for r in conn.execute("SELECT * FROM recipes")}
    assert by_name["Lesser Arcane Elixir"]["category"] == "Elixirs"
    assert by_name["Lesser Arcane Elixir"]["item_id"] == 250342
    assert by_name["Lesser Arcane Elixir"]["skill"] is None
    assert by_name["Greater Mystic Wand"]["category"] == "Wands"
    assert by_name["Greater Mystic Wand"]["skill"] == 175
    assert by_name["Enchant Bracer - Agility"]["category"] == "Bracer Enchants"
    assert by_name["Rough Sharpening Stone"]["skill"] == 1
    assert by_name["Placeholder Blade"]["skill"] is None
    sod_wand = conn.execute("SELECT learn_skill, gray_skill FROM master_recipes WHERE recipe_id=49969").fetchone()
    assert (sod_wand["learn_skill"], sod_wand["gray_skill"]) == (1, 1)

    conn.execute("INSERT INTO enchants VALUES ('Enchant Shirt - Not In Forever', 'Shirt', 1, '[]', '')")
    sync_enchant_list(conn, min_expected=1)
    ench_rj = conn.execute("SELECT reagents_json FROM enchants WHERE name='Enchant Bracer - Agility'").fetchone()[0]
    assert json.loads(ench_rj)[0]["name"] == "Vision Dust"   # Forever recipe's reagents, not the SoD one
    assert conn.execute("SELECT COUNT(*) FROM enchants WHERE name LIKE '%Not In Forever%'").fetchone()[0] == 0

    res = leveling.solve_leveling(conn, 110, "US", "Blacksmithing", start=0, target=10)
    names = [b.get("recipe") or b.get("recipe_name") or b.get("name") or "" for b in res.get("brackets", [])]
    assert "Rough Sharpening Stone" in names
    assert "Placeholder Blade" not in names
    conn.close()
def test_lua_str_escapes_brackets_quotes_and_control_chars():
    import api

    escaped = api._lua_str('[[evil]] "quoted" \\ slash\nline1\r\x07bell')
    assert escaped.startswith('"') and escaped.endswith('"')
    assert "[[" not in escaped and "]]" not in escaped
    assert "\n" not in escaped and "\r" not in escaped and "\x07" not in escaped
    assert '\\"' in escaped and '\\\\' in escaped
    assert api._finite_float(float("nan"), 0.0) == 0.0
    assert api._finite_float(float("inf"), 0.0) == 0.0
    assert api._finite_float(12.345, 0.0) == 12.345


def test_health_ok_and_stale(db, monkeypatch):
    import api
    assert api.health()["ok"] is True
    monkeypatch.setattr(api, "HEALTH_MAX_TICK_AGE_S", -1)
    r = api.health()
    assert r.status_code == 503


def test_liquidity_slow_and_expected_profit():
    import pricing
    ev = {"status": "PROFIT", "net_profit_c": 20000}
    pricing.apply_liquidity(ev, sold_per_day=0.3, sale_rate=0.5, vendor_sell_c=1000)
    assert ev["status"] == "SLOW"
    assert ev["deposit_c"] == 50
    assert ev["expected_profit_c"] == round(0.5 * 20000 - 0.5 * 50)
    ev2 = {"status": "PROFIT", "net_profit_c": 20000}
    pricing.apply_liquidity(ev2, sold_per_day=12, sale_rate=0.4, vendor_sell_c=None)
    assert ev2["status"] == "PROFIT" and ev2["deposit_c"] is None


# ---------------------------------------------------------------- site audit fixes (Dec 2026)
def test_craft_lists_rank_real_opportunities_first():
    import pricing
    rows = [
        {"status": "SLOW", "net_profit_c": 2_830_000},   # e.g. 2 listings at 999g, never sells
        {"status": "NO DATA", "net_profit_c": 0},
        {"status": "PROFIT", "net_profit_c": 50_000},
        {"status": "LOSS", "net_profit_c": -10_000},
        {"status": "TIGHT", "net_profit_c": 5_000},
        {"status": "PROFIT", "net_profit_c": 90_000},
    ]
    rows.sort(key=pricing.craft_sort_key)
    assert [(r["status"], r["net_profit_c"]) for r in rows] == [
        ("PROFIT", 90_000), ("PROFIT", 50_000), ("TIGHT", 5_000), ("SLOW", 2_830_000), ("LOSS", -10_000), ("NO DATA", 0)]


def test_item_page_crafts_get_sales_speed_like_crafting_page(db, monkeypatch):
    import api
    monkeypatch.setattr(api, "get_item_details", lambda conn, iid: {"name": "Linen Cloth", "icon_url": None})
    t = api.get_ticker(HOUSE, 1, 14)
    bolt = next(c for c in t["related_crafts"] if c["name"] == "Bolt of Linen Cloth")
    # no TSM sales data in the fixture -> profitable on paper but SLOW, same as /api/crafts
    assert "sold_per_day" in bolt and bolt["status"] in ("SLOW", "LOSS", "NO DATA")
    assert "cooldown" in bolt
    crafts = {c["name"]: c for c in api.list_crafts(HOUSE, "All")}
    assert crafts["Bolt of Linen Cloth"]["status"] == bolt["status"]


def test_cooldown_flag():
    import api
    assert api._is_cooldown_recipe("Mooncloth") and api._is_cooldown_recipe("Transmute: Arcanite")
    assert not api._is_cooldown_recipe("Bolt of Linen Cloth")


def test_unknown_realm_is_404_for_craft_lists():
    import api
    for fn in (lambda: api.list_crafts(999, "All"), lambda: api.list_enchants(999)):
        with pytest.raises(api.HTTPException) as e:
            fn()
        assert e.value.status_code == 404


def test_root_icons_served():
    import os
    import api
    for name in ("favicon.ico", "apple-touch-icon.png"):
        assert os.path.isfile(os.path.join(api.STATIC_DIR, name))
        resp = api.serve_root_icon(SimpleNamespace(url=SimpleNamespace(path="/" + name)))
        assert resp.media_type in ("image/x-icon", "image/png")


def test_index_has_link_preview_tags_and_small_logo():
    import os
    import api
    html = open(os.path.join(api.STATIC_DIR, "index.html"), encoding="utf-8").read()
    for tag in ('name="description"', 'property="og:title"', 'property="og:image"', 'rel="apple-touch-icon"'):
        assert tag in html
    assert "logo.mp4" not in html and "logo.png" not in html
    for f in ("logo-120.webm", "logo-120.mp4", "logo-120.webp", "og-image.jpg"):
        path = os.path.join(api.STATIC_DIR, "assets", f)
        assert os.path.getsize(path) < 250_000, f
