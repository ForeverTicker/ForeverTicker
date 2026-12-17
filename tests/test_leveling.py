"""Leveling planner tests. Run: python -m pytest -q tests"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "web"))
import leveling as L  # noqa: E402

LINEN, BOLT, THREAD, SHIRT, VEST, RUNE, RBOLT, RBAG, PAT = 2589, 2996, 2320, 2576, 2568, 14047, 14048, 14046, 9000


def item(name, market=None, listed=500, conf=1.0, vendor_sell=0, avg_qty=500, troll=False, bop=False, base=None,
         latest="market", avg7="market", region=None):
    latest = market if latest == "market" else latest
    avg7 = market if avg7 == "market" else avg7
    return {"name": name, "vendor_sell": vendor_sell, "bop": bop, "market": market, "confidence": conf,
            "troll": troll, "avg_qty": avg_qty, "listed": listed, "base": base,
            "latest": latest if listed else None, "avg7": avg7, "region": region}


def recipe(rid, name, out, learn, yellow, gray, cost, mats, yld=1, src="trainer", cooldown=False):
    return {"id": rid, "name": name, "category": None, "out": out, "yield": yld, "learn": learn, "yellow": yellow,
            "gray": gray, "cooldown": cooldown, "cost": cost, "learned_from": src,
            "mats": [{"item_id": i, "qty": q, "how": h, "unit_c": u} for i, q, h, u in mats]}


def tailoring(**over):
    items = {
        LINEN: item("Linen Cloth", 50), BOLT: item("Bolt of Linen Cloth", 150, vendor_sell=40),
        THREAD: item("Coarse Thread", None, listed=0), SHIRT: item("White Linen Shirt", 300, vendor_sell=25),
        VEST: item("Brown Linen Vest", 400, vendor_sell=30),
    }
    recs = [
        recipe(1, "Bolt of Linen Cloth", BOLT, 1, 25, 50, 100, [(LINEN, 2, "buy", 50)]),
        # the engine prices the shirt with a crafted bolt (100) + vendor thread (10)
        recipe(2, "White Linen Shirt", SHIRT, 35, 35, 60, 110, [(BOLT, 1, "craft", 100), (THREAD, 1, "vendor", 10)]),
        recipe(3, "Brown Linen Vest", VEST, 50, 50, 85, 220, [(BOLT, 2, "craft", 100), (THREAD, 2, "vendor", 10)]),
    ]
    d = {"recipes": recs, "items": items, "patterns": {}, "snapshot_age_min": 5}
    d.update(over)
    return d


def shop_total(r):
    return sum(m["subtotal_live_c"] for m in r["shopping_list"])


# --- skill-up chance --------------------------------------------------------
def test_skill_up_chance():
    assert L.skill_up_chance(10, 1, 25, 50) == 1.0            # orange
    assert L.skill_up_chance(25, 1, 25, 50) == 1.0            # first yellow point
    assert L.skill_up_chance(37, 1, 25, 50) == pytest.approx(13 / 25)
    assert L.skill_up_chance(49, 1, 25, 50) == pytest.approx(1 / 25)
    assert L.skill_up_chance(50, 1, 25, 50) == 0.0            # gray
    assert L.skill_up_chance(10, 15, 25, 50) == 0.0           # not learnable yet
    assert L.skill_up_chance(276, 275, 250, 290) == pytest.approx(14 / 40)   # learned above yellow


# --- route basics -----------------------------------------------------------
def test_route_covers_every_point_and_totals_match_shopping_list():
    r = L.plan(tailoring(), 1, 80)
    assert r["uncovered_skills"] == 0
    pts = [b["to_skill"] - b["from_skill"] for b in r["brackets"]]
    assert sum(pts) == 79
    assert r["brackets"][0]["from_skill"] == 1 and r["brackets"][-1]["to_skill"] == 80
    # every copper of the route is on the shopping list (no patterns here)
    assert abs(shop_total(r) - r["total_raw_c"]) <= len(r["shopping_list"]) * 100


def test_gap_is_reported():
    d = tailoring()
    d["recipes"] = [d["recipes"][0]]          # bolts only, gray at 50
    r = L.plan(d, 1, 60)
    assert r["uncovered_skills"] == 10
    assert any(w["code"] == "ROUTE_GAP" for w in r["warnings"])


# --- reuse of crafted materials ----------------------------------------------
def test_bolts_made_early_are_used_later_not_bought_again():
    r = L.plan(tailoring(), 1, 80)
    reused = [m for b in r["brackets"] for m in b["mats"] if m["source"] == "From earlier crafts"]
    assert reused, "later steps should use bolts made for skill-ups"
    bolts_made = sum(b["est_crafts"] for b in r["brackets"] if b["output_item_id"] == BOLT)
    bolts_used = sum(m["qty"] for b in r["brackets"] for m in b["mats"] if m["item_id"] == BOLT)
    linen = next(m for m in r["shopping_list"] if m["item_id"] == LINEN)["qty_needed"]
    # cloth bought = 2 per bolt made + 2 per bolt still needed beyond those
    assert linen == 2 * bolts_made + 2 * max(0, bolts_used - bolts_made)


def test_intermediate_credit_is_capped_at_what_later_steps_use():
    r = L.plan(tailoring(), 1, 80)
    left_bolts = sum(l["qty"] for l in r["leftovers"] if l["item_id"] == BOLT)
    bolts_used = sum(m["qty"] for b in r["brackets"] for m in b["mats"] if m["item_id"] == BOLT)
    # without the cap the route over-made bolts (49 left over in the old test); allow one bracket of slack
    assert left_bolts <= max(10, 0.25 * bolts_used)


# --- materials you can't craft yet ---------------------------------------------
def runecloth(bolt_buy):
    items = {RUNE: item("Runecloth", 400), RBOLT: item("Bolt of Runecloth", bolt_buy, listed=50 if bolt_buy else 0),
             RBAG: item("Runecloth Bag", 5000, vendor_sell=100)}
    recs = [recipe(10, "Bolt of Runecloth", RBOLT, 250, 255, 270, 1600, [(RUNE, 4, "buy", 400)]),
            recipe(11, "Runecloth Bag", RBAG, 200, 230, 260, 8000, [(RBOLT, 5, "craft", 1600)])]
    return {"recipes": recs, "items": items, "patterns": {}, "snapshot_age_min": 5}


def test_material_bought_until_its_recipe_is_learned():
    r = L.plan(runecloth(bolt_buy=2000), 200, 260)
    early = [b for b in r["brackets"] if b["name"] == "Runecloth Bag" and b["from_skill"] < 250]
    assert early, "bag should be used before 250"
    for b in early:
        m = next(m for m in b["mats"] if m["item_id"] == RBOLT)
        assert m["source"] == "AH" and m["unit_live_c"] == 2000


def test_recipe_waits_when_its_material_cannot_be_had_yet():
    r = L.plan(runecloth(bolt_buy=None), 200, 260)
    bag = [b for b in r["brackets"] if b["name"] == "Runecloth Bag"]
    assert all(b["from_skill"] >= 250 for b in bag)
    assert r["uncovered_skills"] > 0          # 200-249 has nothing usable here


# --- patterns -------------------------------------------------------------------
def with_pattern(src, listed=5, market=900, vendor_c=None, troll=False, latest="market", avg7="market"):
    d = tailoring()
    d["recipes"][1]["learned_from"] = src
    d["patterns"] = {"white linen shirt": {"item_id": PAT, "name": "Pattern: White Linen Shirt", "vendor_c": vendor_c}}
    d["items"][PAT] = item("Pattern: White Linen Shirt", market, listed=listed, troll=troll, latest=latest, avg7=avg7)
    return d


def test_drop_pattern_not_listed_now_is_left_out():
    r = L.plan(with_pattern("drop", listed=0), 1, 80)
    assert all(b["name"] != "White Linen Shirt" for b in r["brackets"])
    assert any(w["code"] == "DROP_PATTERNS_SKIPPED" for w in r["warnings"])


def test_troll_priced_pattern_is_not_used():
    r = L.plan(with_pattern("drop", latest=99999999999, avg7=900), 1, 80)
    assert all(b["name"] != "White Linen Shirt" for b in r["brackets"])


@pytest.mark.parametrize("latest,avg7,region,ok", [
    (990, 900, None, True),       # exactly +10%: allowed
    (991, 900, None, False),      # over +10%: skipped
    (500, 900, None, True),       # a deal: allowed
    (1050, None, 1000, True),     # no history here: judged against the region average
    (1101, None, 1000, False),    # ...and skipped when over it by more than 10%
    (900, None, None, False),     # no history anywhere: can't judge, skipped
    (990, 900, 5000, True),       # realm history wins over the region average
    (1000, 900, 5000, False),
])
def test_ah_pattern_within_10_percent_of_fair_price(latest, avg7, region, ok):
    it = item("Pattern", 900, listed=1, latest=latest, avg7=avg7, region=region)
    assert (L.pattern_ah_price(it) is not None) == ok
    if ok:
        assert L.pattern_ah_price(it) == latest


def test_overpriced_ah_pattern_falls_back_to_vendor():
    d = tailoring()
    d["recipes"][0]["gray"] = 40
    del d["recipes"][2]
    d["recipes"][1]["learned_from"] = "vendor"
    d["patterns"] = {"white linen shirt": {"item_id": PAT, "name": "Pattern: White Linen Shirt", "vendor_c": 1200}}
    d["items"][PAT] = item("Pattern", 900, listed=1, latest=1500, avg7=900)    # 67% over its average
    r = L.plan(d, 1, 60)
    shirt = next(b for b in r["brackets"] if b["name"] == "White Linen Shirt")
    assert shirt["pattern_source"] == "Vendor" and shirt["pattern_price_c"] == 1200


def test_vendor_pattern_price_unknown_is_flagged_not_hidden():
    d = tailoring()
    d["recipes"][0]["gray"] = 40                    # bolts stop early, so the shirt and vest must be used
    d["recipes"][1]["learned_from"] = "vendor"
    d["recipes"][2]["learned_from"] = "vendor"
    r = L.plan(d, 1, 80)
    used = {b["name"]: b for b in r["brackets"]}
    assert "White Linen Shirt" in used and "Brown Linen Vest" in used
    for n in ("White Linen Shirt", "Brown Linen Vest"):
        assert used[n]["pattern_source"] == "Vendor" and used[n]["pattern_price_known"] is False
    assert any(w["code"] == "VENDOR_PATTERNS" and "Price unknown" in w["message"] for w in r["warnings"])


def test_two_vendor_patterns_both_on_the_shopping_list():
    d = tailoring()
    d["recipes"][0]["gray"] = 40
    for i, n in ((1, "white linen shirt"), (2, "brown linen vest")):
        d["recipes"][i]["learned_from"] = "vendor"
    d["patterns"] = {"white linen shirt": {"item_id": None, "name": "Pattern: White Linen Shirt", "vendor_c": 500},
                     "brown linen vest": {"item_id": None, "name": "Pattern: Brown Linen Vest", "vendor_c": 700}}
    r = L.plan(d, 1, 80)
    pats = sorted(m["name"] for m in r["shopping_list"] if "Pattern" in m["source"])
    assert pats == ["Pattern: Brown Linen Vest", "Pattern: White Linen Shirt"]


def test_pattern_charged_once_and_price_shown_on_every_bracket():
    d = with_pattern("drop", market=900)
    d["recipes"][0]["gray"] = 40
    del d["recipes"][2]                              # shirt is the only way from 40 to 60
    r = L.plan(d, 1, 60)
    shirt = [b for b in r["brackets"] if b["name"] == "White Linen Shirt"]
    assert shirt
    assert sum(b["pattern_live_c"] for b in shirt) == 900
    assert all(b["pattern_price_c"] == 900 for b in shirt)
    assert sum(m["subtotal_live_c"] for m in r["shopping_list"] if "Pattern" in m["source"]) == 900


# --- modes ------------------------------------------------------------------------
def test_recover_credits_leftovers_and_flat_does_not():
    flat, rec = L.plan(tailoring(), 1, 80, mode="flat"), L.plan(tailoring(), 1, 80, mode="recover")
    assert flat["total_live_c"] == flat["total_raw_c"]
    assert rec["total_recovery_c"] > 0
    assert rec["total_live_c"] == rec["total_raw_c"] - rec["total_recovery_c"]
    credited = sum(b["est_recovery_c"] for b in rec["brackets"])
    assert credited == rec["total_recovery_c"]
    # vendor values: bolts 40, shirts 25, vests 30 (not liquid in this fixture? bolts are: 150*0.95 > 40)
    expected = sum(l["value_c"] for l in rec["leftovers"])
    assert credited <= expected


def test_bop_items_never_sold_on_ah():
    d = tailoring()
    d["items"][SHIRT]["bop"] = True
    unit, how = L.resale(d["items"][SHIRT])
    assert how == "Vendor" and unit == 25


# --- switching ----------------------------------------------------------------------
def test_no_switch_for_a_tiny_saving():
    items = {LINEN: item("Linen Cloth", 50), 1001: item("A"), 1002: item("B")}
    recs = [recipe(21, "A", 1001, 1, 100, 101, 1000, [(LINEN, 20, "buy", 50)]),
            recipe(22, "B", 1002, 1, 100, 101, 990, [(LINEN, 20, "buy", 49.5)])]
    d = {"recipes": recs, "items": items, "patterns": {}, "snapshot_age_min": 5}
    r = L.plan(d, 1, 50)
    assert len(r["brackets"]) == 1             # 10c cheaper per point is not worth learning a second recipe


def test_cooldown_recipes_left_out():
    d = tailoring()
    d["recipes"][0]["cooldown"] = True
    r = L.plan(d, 1, 40)
    assert all(b["name"] != "Bolt of Linen Cloth" for b in r["brackets"])
    assert "Bolt of Linen Cloth" in r["excluded_cooldowns"]


# --- invariants ---------------------------------------------------------------------
def test_orange_points_take_exactly_one_craft_each():
    d = tailoring()
    r = L.plan(d, 1, 25)                      # bolts are orange 1-24
    assert len(r["brackets"]) == 1
    assert r["brackets"][0]["est_crafts"] == 24


@pytest.mark.parametrize("fixture,start,target", [("tailoring", 1, 80), ("runecloth", 200, 260)])
@pytest.mark.parametrize("mode", ["flat", "recover"])
def test_route_cost_equals_shopping_list(fixture, start, target, mode):
    d = tailoring() if fixture == "tailoring" else runecloth(2000)
    r = L.plan(d, start, target, mode=mode)
    # rounding: each shopping line rounds its quantity up once
    slack = sum(m["unit_live_c"] for m in r["shopping_list"])
    assert r["total_raw_c"] <= shop_total(r) <= r["total_raw_c"] + slack
    assert r["total_raw_c"] == sum(b["est_raw_c"] for b in r["brackets"])
    assert r["total_live_c"] == sum(b["est_live_c"] for b in r["brackets"])


def test_wiki_table_reader():
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))
    import import_recipe_sources as W
    html = ('<table><tr><th>Item</th><th>Skill</th><th>Type</th><th>New?</th><th>Source</th></tr>'
            '<tr><td><a>[Gray Woolen Shirt]</a></td><td>80</td><td></td><td>Old</td><td>Trainer</td></tr>'
            '<tr><td>Flame Sash</td><td>85</td><td></td><td>NEW</td><td>Vendor</td></tr>'
            '<tr><td>Odd</td><td>?</td><td></td><td>NEW</td><td>?</td></tr></table>'
            '<table><tr><th>Other</th></tr><tr><td>x</td></tr></table>')
    assert W.rows_from(html) == [("Gray Woolen Shirt", 80, "trainer"), ("Flame Sash", 85, "vendor")]


def test_skipped_recipe_is_left_out_and_route_recalculated():
    d = tailoring()
    d["recipes"][0]["gray"] = 40
    before = L.plan(d, 1, 80)
    assert any(b["recipe_id"] == 2 for b in before["brackets"])
    after = L.plan(d, 1, 80, skip={2})
    assert all(b["recipe_id"] != 2 for b in after["brackets"])
    assert after["skipped_by_you"] == [{"recipe_id": 2, "name": "White Linen Shirt"}]
    assert any(w["code"] == "SKIPPED_BY_YOU" for w in after["warnings"])
    # bolts cover 1-40 and the vest 50-80, but 40-50 had only the shirt: the route
    # must report that gap instead of pretending it's covered
    assert before["uncovered_skills"] == 0
    assert after["uncovered_skills"] == 10
    assert any(w["code"] == "ROUTE_GAP" and "first at 40" in w["message"] for w in after["warnings"])


def test_vendor_thread_bought_from_vendor_with_no_stock_warning():
    r = L.plan(tailoring(), 1, 80)
    thread = [m for m in r["shopping_list"] if m["item_id"] == THREAD]
    assert thread and thread[0]["source"] == "Vendor" and thread[0]["unit_live_c"] == 10
    assert thread[0]["avail_qty"] is None and not thread[0]["low_stock"]     # vendors don't run out
    assert any(w["code"] == "VENDOR_MATS" for w in r["warnings"])
    assert not any(w["code"] in ("LOW_STOCK", "OUT_OF_STOCK") and "Thread" in w["message"] for w in r["warnings"])


def test_recipe_needing_soulbound_mats_is_left_out_of_routes():
    d = tailoring()
    d["recipes"][0]["mats"].append({"item_id": 12662, "qty": 6, "how": "farm", "unit_c": None, "confidence": None})
    r = L.plan(d, 1, 80)
    assert all(b["recipe_id"] != d["recipes"][0]["id"] for b in r["brackets"])


def test_price_now_buys_shopping_list_off_listings():
    out = {"total_raw_c": 1000, "total_live_c": 900,
           "shopping_list": [{"item_id": 1, "source": "AH", "qty_needed": 5, "unit_live_c": 100, "subtotal_live_c": 500},
                             {"item_id": 2, "source": "Vendor", "qty_needed": 2, "unit_live_c": 50, "subtotal_live_c": 100},
                             {"item_id": 3, "source": "AH", "qty_needed": 4, "unit_live_c": 10, "subtotal_live_c": 40}]}
    L.price_now(out, {1: ([80, 120], [3, 10]), 3: ([10], [2])})
    a, v, c = out["shopping_list"]
    assert a["subtotal_now_c"] == 3 * 80 + 2 * 120 and a["unit_now_c"] == 96
    assert v["subtotal_now_c"] == 100 and c["short_now"] == 2
    assert out["total_raw_now_c"] == 1000 - 20 and out["total_now_c"] == 880 and not out["now_complete"]
