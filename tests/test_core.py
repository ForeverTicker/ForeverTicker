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
def test_reagent_prefers_cheaper_of_vendor_and_ah(db):
    import pricing
    book = pricing.load_price_book(db, HOUSE)
    # Coarse Thread: vendor 10c, AH 8c -> AH wins
    assert book.reagent_unit(3, "Coarse Thread") == (8, pricing.SRC_LIVE)
    # Empty Vial: vendor only
    assert book.reagent_unit(6, "Empty Vial") == (50, pricing.SRC_VENDOR)
    # Peacebloom: no live price -> TSM region fallback
    assert book.reagent_unit(5, "Peacebloom") == (300, pricing.SRC_TSM_REGION)


def test_cost_recipe_yield_math(db):
    import pricing
    book = pricing.load_price_book(db, HOUSE)
    rec = db.execute("SELECT * FROM recipes WHERE name = 'Healing Potion'").fetchone()
    ev = pricing.cost_recipe(rec, book)
    # batch = 300 + 50 + 8 = 358 for 2 potions
    assert ev["batch_cost_c"] == 358
    assert ev["craft_cost_c"] == 179
    assert ev["sell_price_c"] == 2000
    assert ev["net_profit_c"] == 1900 - 179
    assert ev["batch_profit_c"] == round(2000 * 2 * 0.95) - 358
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
    # craft row for Healing Potion: batch cost 358, yield 2, not partial
    assert re.search(r"\[4\] = \{358,\d+,\d+,2,0,0\},", txt)
    # craft_reagents use resolved item ids
    assert "{3,1,8}" in txt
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
    crowd_block = txt.split("crowd = {", 1)[1].split("},\n  leveling", 1)[0]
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
    assert t["this_recipe"]["batch_cost_c"] == 358
    crafts = api.list_crafts(HOUSE, "All")
    pot = next(c for c in crafts if c["name"] == "Healing Potion")
    assert pot["craft_cost_c"] == 179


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
        disenchants=[[NOW - 30, 4, mat, 2], [NOW - 20, 4, 999999, 1]],  # second row: not an enchanting mat
    )
    res = upload(payload, _req("127.0.0.1", {"cf-connecting-ip": "198.51.100.9"}))
    assert res["disenchants_accepted"] == 1
    assert db.execute("SELECT COUNT(*) FROM crowd_de_events WHERE src_item_id = 4").fetchone()[0] == 1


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
