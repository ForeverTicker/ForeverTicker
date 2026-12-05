import json
import time

import pytest

from conftest import HOUSE, NOW

PROF = "Testcraft"


@pytest.fixture
def lvl_db(db):
    """A tiny profession: R1 (orange to 20, gray 40) on a live AH reagent, R2 (from 25) on a reagent
    with no live listing but a TSM price, and R3 with missing skill data."""
    db.executemany("INSERT OR REPLACE INTO items (item_id, name) VALUES (?, ?)",
                   [(501, "Test Ore"), (502, "Test Gem"), (601, "Test Bar"), (602, "Test Ring"), (603, "Test Broken")])
    db.execute("INSERT OR REPLACE INTO hourly_ticks VALUES (?, 501, ?, 100, 100, 1000)", (HOUSE, NOW))
    db.execute("INSERT OR REPLACE INTO tsm_region (region, item_id, name, market_value, updated_at) "
               "VALUES ('us', 502, 'Test Gem', 200, '2026-12-05')")
    db.execute("DELETE FROM master_recipes WHERE profession = ?", (PROF,))
    rows = [
        (9001, "Test Bar", PROF, "Bars", 1, 20, 30, 40, 601, 1, json.dumps([{"item_id": 501, "name": "Test Ore", "qty": 1}])),
        (9002, "Test Ring", PROF, "Rings", 25, 35, 45, 55, 602, 1, json.dumps([{"item_id": 502, "name": "Test Gem", "qty": 1}])),
        (9003, "Test Broken", PROF, "Misc", 1, None, None, 50, 603, 1, json.dumps([{"item_id": 501, "name": "Test Ore", "qty": 1}])),
    ]
    db.executemany(
        "INSERT INTO master_recipes (recipe_id, name, profession, category, learn_skill, yellow_skill, green_skill, "
        "gray_skill, output_item_id, yield_qty, reagents_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
    db.commit()
    yield db
    db.execute("DELETE FROM master_recipes WHERE profession = ?", (PROF,))
    db.execute("DELETE FROM daily_ohlc WHERE item_id = 501")
    db.commit()


# ------------------------------------------------------------------ leveling
def test_skill_up_odds_match_classic_formula():
    import leveling
    p = leveling._skill_up_prob
    assert p(10, 1, 20, 30, 40) == 1.0                    # orange
    assert p(30, 1, 20, 30, 40) == pytest.approx(0.5)     # green starts ~50%
    assert p(39, 1, 20, 30, 40) == pytest.approx(0.05)    # one below gray: 1/(gray-yellow), not 15%
    assert p(40, 1, 20, 30, 40) == 0.0


def test_route_uses_tsm_fallback_and_skips_missing_skills(lvl_db):
    import leveling
    res = leveling.solve_leveling(lvl_db, HOUSE, "us", PROF, start=1, target=50)
    names = {b["name"] for b in res["brackets"]}
    assert "Test Ring" in names, "recipe on a reagent with no live listing must use the TSM price"
    assert "Test Broken" not in names
    codes = {w["code"] for w in res["warnings"]}
    assert "SKILL_DATA_MISSING" in codes
    assert "OUT_OF_STOCK" in codes                       # Test Gem priced from TSM
    assert res["uncovered_skills"] == 0


def test_solver_leaves_recipe_near_gray(lvl_db):
    import leveling
    lvl_db.execute("INSERT OR REPLACE INTO hourly_ticks VALUES (?, 502, ?, 300, 300, 500)", (HOUSE, NOW))
    lvl_db.execute("UPDATE tsm_region SET market_value = 300 WHERE item_id = 502")  # not a price spike
    lvl_db.commit()
    res = leveling.solve_leveling(lvl_db, HOUSE, "us", PROF, start=1, target=50)
    # At 33, Test Bar (100c, gray 40) needs 2.9 crafts per point -> ~329c with the RNG buffer, so the
    # orange Test Ring (300c) is cheaper. The old odds (floor at 15%) said Bar was ~291c and kept it.
    at_33 = next(b for b in res["brackets"] if b["from_skill"] <= 33 < b["to_skill"])
    assert at_33["name"] == "Test Ring"
    lvl_db.execute("DELETE FROM hourly_ticks WHERE item_id = 502")
    lvl_db.commit()


def test_overpay_knob_flags_spiked_reagent(lvl_db):
    import leveling
    today = time.strftime("%Y-%m-%d", time.gmtime())
    lvl_db.execute("INSERT OR REPLACE INTO daily_ohlc (house_id, item_id, day, open_c, high_c, low_c, close_c, avg_qty, ticks) "
                   "VALUES (?, 501, ?, 50, 50, 50, 50, 100, 1)", (HOUSE, today))
    lvl_db.commit()
    res = leveling.solve_leveling(lvl_db, HOUSE, "us", PROF, start=1, target=20, max_overpay_pct=25)
    assert any(m["is_spiked"] for m in res["shopping_list"] if m["name"] == "Test Ore")
    assert res["route_overpay_pct"] > 25
    assert "PRICE_SPIKE" in {w["code"] for w in res["warnings"]}


def test_unverified_pattern_is_flagged(lvl_db):
    import leveling
    res = leveling.solve_leveling(lvl_db, HOUSE, "us", PROF, start=1, target=20)
    assert res["brackets"][0]["pattern_source"] == "Trainer?"
    assert "PATTERN_UNVERIFIED" in {w["code"] for w in res["warnings"]}


def test_smart_resale_capped_by_market_depth():
    import leveling
    detail = {"ah_item": 1000.0, "alt_item": 100.0, "alt_tag": "DE", "spd": 16.0}  # 16/day region -> 14 in a week here
    total, tag = leveling.capped_recovery(60, detail)
    assert total == 14 * 1000 + 46 * 100
    assert tag == "AH+DE"
    assert leveling.capped_recovery(5, detail) == (5000, "AH")
    assert leveling.capped_recovery(10, {"ah_item": 1000.0, "alt_item": 0.0, "alt_tag": "", "spd": 0.0}) == (0, "")


# ------------------------------------------------------------------ disenchanting
def test_implausible_de_results_rejected():
    import disenchant
    assert disenchant.plausible_event("armor", 16, [(10940, 3)])            # Strange Dust from a level-18 green
    assert not disenchant.plausible_event("armor", 16, [(20725, 1)])        # Nexus Crystal: impossible
    assert not disenchant.plausible_event("armor", 16, [(10940, 40)])       # 40 dust from one item
    assert disenchant.plausible_event("armor", 16, [(10998, 1)])            # neighbouring band's essence: allowed


def test_fake_uploads_do_not_move_odds(db):
    import api  # noqa: F401  (creates crowd_de_events)
    import disenchant
    db.execute("INSERT OR REPLACE INTO items (item_id, name, meta_json) VALUES (700, 'Test Green Boots', ?)",
               (json.dumps({"src": "bnet_forever", "quality_type": "UNCOMMON", "class_id": 4,
                            "inventory_type": "FEET", "ilvl": 18}),))
    db.execute("DELETE FROM crowd_de_events WHERE src_item_id = 700")
    db.executemany(
        "INSERT INTO crowd_de_events (house_id, src_item_id, results, cast_ts, received_at, contrib_hash, dedupe_key) "
        "VALUES (?, 700, ?, ?, ?, ?, ?)",
        [(HOUSE, "[[20725,1]]", NOW - i, NOW, "evil", f"fake-{i}") for i in range(50)]
        + [(HOUSE, "[[10940,2]]", NOW - i, NOW, f"c{i % 30}", f"real-{i}") for i in range(30)],
    )
    db.commit()
    disenchant.refresh_observations(db, force=True)
    m = disenchant.band_model("armor", 18)
    assert m["n"] == 30
    assert all(20725 not in dict(ev) for ev in m["events"])
    assert disenchant.observations_json()["events_rejected"] >= 50
    db.execute("DELETE FROM crowd_de_events WHERE src_item_id = 700")
    db.commit()
    disenchant.refresh_observations(db, force=True)


def test_contributor_cap(db):
    import api  # noqa: F401  (creates crowd_de_events)
    import disenchant
    db.execute("INSERT OR REPLACE INTO items (item_id, name, meta_json) VALUES (701, 'Test Green Gloves', ?)",
               (json.dumps({"src": "bnet_forever", "quality_type": "UNCOMMON", "class_id": 4,
                            "inventory_type": "HAND", "ilvl": 28}),))
    db.executemany(
        "INSERT INTO crowd_de_events (house_id, src_item_id, results, cast_ts, received_at, contrib_hash, dedupe_key) "
        "VALUES (?, 701, '[[11083,1]]', ?, ?, 'spammer', ?)",
        [(HOUSE, NOW - i, NOW, f"spam-{i}") for i in range(100)],
    )
    db.commit()
    disenchant.refresh_observations(db, force=True)
    assert disenchant.band_model("armor", 28)["n"] == disenchant.MAX_EVENTS_PER_CONTRIBUTOR
    db.execute("DELETE FROM crowd_de_events WHERE src_item_id = 701")
    db.commit()
    disenchant.refresh_observations(db, force=True)


def test_large_batch_is_bounded_and_cached():
    import disenchant
    prices = {i: (1000, 1000) for i in disenchant.ALL_MAT_IDS}
    t0 = time.time()
    a = disenchant.evaluate("rare", 60, prices, batch=1000, cost_per_item_c=500)
    first = time.time() - t0
    t1 = time.time()
    b = disenchant.evaluate("rare", 60, prices, batch=1000, cost_per_item_c=500)
    assert a == b
    assert first < 5 and time.time() - t1 < first


def test_de_mat_price_falls_back_to_tsm(db):
    import api
    db.execute("INSERT OR REPLACE INTO tsm_region (region, item_id, name, market_value, updated_at) "
               "VALUES ('us', 11176, 'Dream Dust', 4321, '2026-12-05')")
    db.commit()
    api._cache.clear()
    assert api.de_mat_prices(db, HOUSE, [11176])[11176] == (4321, 4321)
    db.execute("DELETE FROM tsm_region WHERE item_id = 11176")
    db.commit()
    api._cache.clear()


def test_vendor_staple_beats_a_thin_cheaper_ah_listing(lvl_db):
    """The Tailoring 1-300 bug, in miniature.

    A recipe needs far more Fine Thread than the AH has listed, and the few that
    are listed are a copper under the vendor price. The route must buy at the
    vendor, which never runs out, and must not warn about auction-house depth.
    """
    import leveling
    lvl_db.executemany("INSERT OR REPLACE INTO items (item_id, name) VALUES (?, ?)",
                       [(2321, "Fine Thread"), (604, "Test Bolt")])
    lvl_db.execute("INSERT INTO vendor_prices VALUES ('Fine Thread', 100)")
    # 3 listed at 99c, against a route that needs many more than 3
    lvl_db.execute("INSERT OR REPLACE INTO hourly_ticks VALUES (?, 2321, ?, 99, 99, 3)", (HOUSE, NOW))
    lvl_db.execute(
        "INSERT INTO master_recipes (recipe_id, name, profession, category, learn_skill, yellow_skill, "
        "green_skill, gray_skill, output_item_id, yield_qty, reagents_json) VALUES "
        "(9004, 'Test Bolt', ?, 'Cloth', 55, 65, 75, 85, 604, 1, ?)",
        (PROF, json.dumps([{"item_id": 2321, "name": "Fine Thread", "qty": 2}])))
    lvl_db.commit()

    # 55-80 is a range only the thread recipe covers, so the route has to use it
    res = leveling.solve_leveling(lvl_db, HOUSE, "us", PROF, start=55, target=80)

    thread = next((m for m in res["shopping_list"] if m["item_id"] == 2321), None)
    assert thread, "Fine Thread should be on the shopping list"
    assert thread["source"].startswith("Vendor"), f"bought from {thread['source']}, not a vendor"
    assert thread["unit_live_c"] == 100, "the vendor price, not the 99c AH listing"
    assert not thread["low_stock"], "an unlimited vendor item is never low on stock"
    assert "LOW_STOCK" not in {w["code"] for w in res["warnings"]}
