"""WoW Forever-sourced data: opt-in game-data uploads, inference, and their use in routes and pricing."""
import json
from types import SimpleNamespace

import pytest

from conftest import HOUSE, NOW

PROF = "Tailoring"


def _req(ip="198.51.100.77"):
    return SimpleNamespace(client=SimpleNamespace(host="127.0.0.1"), headers={"cf-connecting-ip": ip}, method="POST")


def _upload(rows, ip="198.51.100.77"):
    import api
    import crowd
    routes = api.app.routes
    if isinstance(routes, dict):
        fn = routes[("POST", "/api/crowd/upload")]
    else:
        fn = next(r.endpoint for r in routes if getattr(r, "path", "") == "/api/crowd/upload")
    return fn(crowd.CrowdUploadPayload(house_id=HOUSE, game_data=rows), _req(ip))


@pytest.fixture
def clean(db):
    import api  # noqa: F401  (creates the tables)
    for t in ("forever_skill_obs", "forever_trainer_obs", "forever_vendor_obs",
              "forever_trainer_recipes", "forever_vendor_items"):
        db.execute(f"DELETE FROM {t}")
    db.execute("DELETE FROM master_recipes WHERE recipe_id IN (7001, 7002)")
    db.commit()
    yield db
    for t in ("forever_skill_obs", "forever_trainer_obs", "forever_vendor_obs",
              "forever_trainer_recipes", "forever_vendor_items"):
        db.execute(f"DELETE FROM {t}")
    db.execute("DELETE FROM master_recipes WHERE recipe_id IN (7001, 7002)")
    db.commit()


def test_parse_rows_strict():
    import forever_obs as fo
    ok = fo.parse_row(["skill", NOW, "Tailoring", "75", "2996", "2", "Bolt of Linen Cloth"], NOW)
    assert ok == ("forever_skill_obs", ("tailoring", "Bolt of Linen Cloth", 2996, 75, 2, NOW))
    assert fo.parse_row(["skill", NOW, "Basket Weaving", 75, 0, 2, "X"], NOW) is None     # not a profession
    assert fo.parse_row(["skill", NOW, "Tailoring", 999, 0, 2, "X"], NOW) is None         # skill out of range
    assert fo.parse_row(["vendor", NOW, 2320, 10, 1, 0], NOW) == ("forever_vendor_obs", (2320, 10, 1, 0, NOW))
    assert fo.parse_row(["vendor", NOW + 9999, 2320, 10, 1, 0], NOW) is None              # future timestamp
    assert fo.parse_row(["trainer", NOW, "Tailoring", 50, 500, "Linen Bag"], NOW)[0] == "forever_trainer_obs"


def test_threshold_inference():
    import forever_obs as fo
    # orange at 60, yellow at 61..75, green from 76 (seen exactly at the change), gray from 90 (gap 84..90)
    obs = [(60, 0), (61, 1), (75, 1), (76, 2), (84, 2), (90, 3)]
    assert fo._threshold(obs, 1) == 61
    assert fo._threshold(obs, 2) == 76
    assert fo._threshold(obs, 3) == 87        # middle of the 85..90 gap


def test_upload_trains_skills_trainers_and_vendors(clean):
    import forever_obs as fo
    clean.execute(
        "INSERT INTO master_recipes (recipe_id, name, profession, category, learn_skill, yellow_skill, green_skill, "
        "gray_skill, output_item_id, yield_qty, reagents_json) VALUES (7001, 'Test Linen Bag', 'Tailoring', 'Bags', "
        "1, 1, 1, 1, 4238, 1, '[]')")
    clean.commit()
    rows = [
        ["skill", NOW - 50, "Tailoring", "44", "4238", "0", "Test Linen Bag"],
        ["skill", NOW - 40, "Tailoring", "45", "4238", "1", "Test Linen Bag"],
        ["skill", NOW - 30, "Tailoring", "70", "4238", "2", "Test Linen Bag"],
        ["skill", NOW - 20, "Tailoring", "85", "4238", "3", "Test Linen Bag"],
        ["trainer", NOW - 10, "Tailoring", "45", "350", "Test Linen Bag"],
        ["vendor", NOW - 5, "2320", "40", "4", "0"],      # Coarse Thread-like: 4 for 40c -> 10c each
        ["vendor", NOW - 5, "4340", "500", "1", "1"],     # limited supply: not a dependable vendor source
        ["skill", NOW, "Not A Profession", "1", "0", "0", "junk"],
    ]
    res = _upload(rows)
    assert res["game_data_accepted"] == 7
    stats = fo.apply_to_db(clean, force=True)   # (the upload may already have applied them)
    assert stats["trainer"] == 1 and stats["vendor"] == 2
    r = clean.execute("SELECT learn_skill, yellow_skill, gray_skill, skill_src FROM master_recipes WHERE recipe_id = 7001").fetchone()
    assert (r["learn_skill"], r["yellow_skill"], r["skill_src"]) == (45, 45, "forever")
    assert 71 <= r["gray_skill"] <= 85
    assert fo.trainer_recipe(clean, "Tailoring", "Test Linen Bag") == (45, 350)
    assert fo.vendor_items(clean) == {2320: 10}


def test_leveling_uses_trainer_fee_and_forever_vendor(clean):
    import forever_obs as fo
    import leveling
    clean.executemany("INSERT OR REPLACE INTO items (item_id, name) VALUES (?, ?)",
                      [(2320, "Test Thread"), (4238, "Test Linen Bag")])
    clean.execute(
        "INSERT INTO master_recipes (recipe_id, name, profession, category, learn_skill, yellow_skill, green_skill, "
        "gray_skill, output_item_id, yield_qty, reagents_json) VALUES (7002, 'Test Linen Bag', 'Tailoring', 'Bags', "
        "1, 20, 30, 40, 4238, 1, ?)", (json.dumps([{"item_id": 2320, "name": "Test Thread", "qty": 3}]),))
    clean.commit()
    _upload([["trainer", NOW - 10, "Tailoring", "1", "250", "Test Linen Bag"],
             ["vendor", NOW - 5, "2320", "40", "4", "0"]], ip="198.51.100.78")
    fo.apply_to_db(clean, force=True)
    res = leveling.solve_leveling(clean, HOUSE, "us", PROF, start=1, target=20)
    b = next(b for b in res["brackets"] if b["name"] == "Test Linen Bag")
    assert b["pattern_source"] == "Trainer" and b["pattern_live_c"] == 250
    assert any(m["source"] == "Training fee" for m in res["shopping_list"])
    thread = next(m for m in res["shopping_list"] if m["name"] == "Test Thread")
    assert thread["source"] == "Vendor" and thread["unit_live_c"] == 10


def test_forever_only_enchanting_material_counts(db):
    import api  # noqa: F401
    import disenchant
    # A material that exists only in WoW Forever (catalog says Trade Goods / Enchanting)
    db.execute("INSERT OR REPLACE INTO items (item_id, name, meta_json) VALUES (250001, 'Test Forever Essence', ?)",
               (json.dumps({"src": "bnet_forever", "class_id": 7, "subclass": "Enchanting"}),))
    db.execute("INSERT OR REPLACE INTO items (item_id, name, meta_json) VALUES (702, 'Test Green Cloak', ?)",
               (json.dumps({"src": "bnet_forever", "quality_type": "UNCOMMON", "class_id": 4,
                            "inventory_type": "CLOAK", "ilvl": 33}),))
    db.executemany(
        "INSERT INTO crowd_de_events (house_id, src_item_id, results, cast_ts, received_at, contrib_hash, dedupe_key) "
        "VALUES (?, 702, ?, ?, ?, ?, ?)",
        [(HOUSE, "[[250001,1]]", NOW - i, NOW, f"c{i}", f"fe-{i}") for i in range(10)],
    )
    db.commit()
    disenchant.refresh_observations(db, force=True)
    model = disenchant.band_model("armor", 33)
    assert model["n"] == 10
    assert 250001 in disenchant.known_mat_ids()
    res = disenchant.evaluate("armor", 33, {250001: (5000, 5000)}, batch=10)
    assert any(o["name"] == "Test Forever Essence" for o in res["outcomes"])
    db.execute("DELETE FROM crowd_de_events WHERE src_item_id = 702")
    db.commit()
    disenchant.refresh_observations(db, force=True)


def test_forever_first_prior_weight():
    import disenchant
    assert disenchant.PRIOR_STRENGTH == 20
    w80 = 80 / (disenchant.PRIOR_STRENGTH + 80)
    assert w80 >= disenchant.FOREVER_TRUST_WEIGHT     # 80 logged DEs -> labelled "Forever data"


def test_vendor_sale_rows_parse_strictly():
    import forever_obs
    assert forever_obs.parse_row(["vsale", NOW, 2589, 20, 13], NOW) == ("forever_vendor_sales", (2589, 20, 13, NOW))
    assert forever_obs.parse_row(["vsale", NOW, 2589, 0, 13], NOW) is None        # no quantity
    assert forever_obs.parse_row(["vsale", NOW, 2589, 20, 0], NOW) is None        # no price
    assert forever_obs.parse_row(["vsale", NOW, 2589, 20], NOW) is None           # missing field
    assert forever_obs.parse_row(["vsale", NOW, "x", 20, 13], NOW) is None        # not a number


def test_vendor_rate_from_uploads(db):
    import forever_obs
    import api  # noqa: F401
    db.execute("DELETE FROM forever_vendor_sales")
    db.commit()
    _upload([["vsale", NOW - 100, 2589, 20, 13], ["vsale", NOW - 50, 2589, 15, 13]], ip="198.51.100.10")
    _upload([["vsale", NOW - 40, 2589, 35, 13]], ip="198.51.100.11")
    _upload([["vsale", NOW - 30, 2589, 999, 5000]], ip="198.51.100.12")   # wrong sell price: ignored
    rate = forever_obs.vendor_rate(db, HOUSE, 2589, NOW)
    assert rate["units_7d"] == 70 and rate["sales_7d"] == 3
    assert rate["reporters_7d"] == 2 and rate["unit_sell_c"] == 13
    assert rate["units_per_day"] == 10.0
    # stored rows carry the realm, never an IP
    cols = [r[1] for r in db.execute("PRAGMA table_info(forever_vendor_sales)")]
    assert "ip" not in " ".join(cols).lower()
    db.execute("DELETE FROM forever_vendor_sales")
    db.commit()
