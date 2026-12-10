import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "web"))
import consumes as C  # noqa: E402

FLASK, LOTUS, DREAMFOIL, VIAL, MONGOOSE, SUNGRASS, BOLT, CLOTH, RUNE = 1, 2, 3, 4, 5, 6, 7, 8, 9


def m(item, qty, how, unit=None):
    return {"item_id": item, "qty": qty, "how": how, "unit_c": unit}


def test_walk_buys_cheapest_first_and_reports_shortfall():
    assert C.walk([100, 120, 200], [2, 3, 5], 4) == {"cost": 440, "filled": 4, "short": 0, "top_unit": 120}
    assert C.walk([100], [2], 5)["short"] == 3
    assert C.walk([], [], 3) == {"cost": 0, "filled": 0, "short": 3, "top_unit": None}


def test_shared_material_is_bought_in_one_walk():
    # Flask: 1 Lotus + 30 Dreamfoil + 1 vial(vendor 400); Mongoose: 1 Lotus + 2 Sungrass + vial
    recipes = {FLASK: ([m(LOTUS, 1, "buy"), m(DREAMFOIL, 30, "buy"), m(VIAL, 1, "vendor", 400)], 1),
               MONGOOSE: ([m(LOTUS, 1, "buy"), m(SUNGRASS, 2, "buy"), m(VIAL, 1, "vendor", 400)], 1)}
    depth = {LOTUS: ([1000, 2000], [2, 10]), DREAMFOIL: ([50], [100]), SUNGRASS: ([30], [100]),
             FLASK: ([20000], [5]), MONGOOSE: ([1500], [50])}
    r = C.plan([(FLASK, 2), (MONGOOSE, 3)], recipes, {}, depth, {FLASK: "craft", MONGOOSE: "craft"})
    lotus = [x for x in r["materials"] if x["item_id"] == LOTUS][0]
    assert lotus["need"] == 5 and lotus["cost"] == 2 * 1000 + 3 * 2000      # one walk, not two
    vial = [x for x in r["materials"] if x["item_id"] == VIAL][0]
    assert vial["need"] == 5 and vial["cost"] == 2000
    assert r["totals"]["ah"] == 2 * 20000 + 3 * 1500
    assert r["totals"]["craft"] == 8000 + 60 * 50 + 6 * 30 + 2000
    # line shares add up to the material bill
    assert sum(l["craft"]["cost"] for l in r["lines"]) == r["totals"]["craft"]


def test_crafted_parts_are_broken_down_and_farm_listed():
    recipes = {FLASK: ([m(BOLT, 2, "craft"), m(RUNE, 1, "farm")], 1)}
    makers = {BOLT: ([m(CLOTH, 5, "buy")], 1)}
    r = C.plan([(FLASK, 3)], recipes, makers, {CLOTH: ([10], [100])})
    mats = {x["item_id"]: x for x in r["materials"]}
    assert mats[CLOTH]["need"] == 30 and mats[CLOTH]["cost"] == 300
    assert mats[RUNE]["how"] == "farm" and mats[RUNE]["need"] == 3
    assert r["lines"][0]["craft"]["farm"] == {RUNE: 3}


def test_yield_rounds_crafts_up():
    recipes = {FLASK: ([m(CLOTH, 2, "buy")], 3)}            # makes 3 per craft
    r = C.plan([(FLASK, 4)], recipes, {}, {CLOTH: ([10], [100])})
    assert r["lines"][0]["crafts"] == 2
    assert r["materials"][0]["need"] == 4


def test_short_materials_mark_craft_incomplete_and_best_picks_ah():
    recipes = {FLASK: ([m(LOTUS, 1, "buy")], 1)}
    r = C.plan([(FLASK, 3)], recipes, {}, {LOTUS: ([10], [1]), FLASK: ([500], [9])})
    l = r["lines"][0]
    assert l["craft"]["complete"] is False and l["cheaper"] == "ah"
    assert r["totals"]["craft_complete"] is False and r["totals"]["best"] == 1500


def test_not_craftable_item_only_has_ah():
    r = C.plan([(FLASK, 2)], {}, {}, {FLASK: ([300], [5])})
    assert r["lines"][0]["craft"] is None and r["totals"]["ah"] == 600 and not r["totals"]["craft_covers_all"]


def _two_item_setup():
    recipes = {FLASK: ([m(LOTUS, 1, "buy"), m(VIAL, 1, "vendor", 400)], 1),
               MONGOOSE: ([m(SUNGRASS, 2, "buy"), m(VIAL, 1, "vendor", 400)], 1)}
    depth = {LOTUS: ([1000], [10]), SUNGRASS: ([30], [100]), VIAL: ([], []),
             FLASK: ([20000], [5]), MONGOOSE: ([300], [50]), RUNE: ([700], [10])}
    return recipes, depth


def test_default_choice_is_the_cheaper_way_and_your_total_matches_best():
    recipes, depth = _two_item_setup()
    r = C.plan([(FLASK, 2), (MONGOOSE, 3), (RUNE, 1)], recipes, {}, depth)
    chosen = {l["item_id"]: l["chosen"] for l in r["lines"]}
    assert chosen == {FLASK: "craft", MONGOOSE: "ah", RUNE: "ah"}
    assert r["totals"]["mine"] == r["totals"]["best"] == 2 * 1400 + 3 * 300 + 700
    # materials list covers only what you're crafting (the flasks)
    assert {x["item_id"] for x in r["materials"]} == {LOTUS, VIAL}


def test_your_picks_override_and_reprice_the_material_bill():
    recipes, depth = _two_item_setup()
    r = C.plan([(FLASK, 2), (MONGOOSE, 3), (RUNE, 1)], recipes, {}, depth,
               {FLASK: "ah", MONGOOSE: "craft", RUNE: "craft"})
    chosen = {l["item_id"]: l["chosen"] for l in r["lines"]}
    assert chosen == {FLASK: "ah", MONGOOSE: "craft", RUNE: "ah"}      # rune has no recipe
    assert r["totals"]["mine"] == 2 * 20000 + (6 * 30 + 3 * 400) + 700
    assert {x["item_id"] for x in r["materials"]} == {SUNGRASS, VIAL}
    assert r["totals"]["mine_complete"]


def test_now_cost_buys_live_listings_and_picks_cheapest_way():
    # Hide of the Wild's case: a part the engine crafts is cheaper bought right now
    mats = [{"item_id": 1, "qty": 10, "how": "buy", "unit_c": 61576},
            {"item_id": 2, "qty": 3, "how": "craft", "unit_c": 193057},
            {"item_id": 3, "qty": 8, "how": "vendor", "unit_c": 5000}]
    makers = {2: ([{"item_id": 4, "qty": 1, "how": "buy", "unit_c": 190000}], 1)}
    depth = {1: ([43000, 45000], [4, 100]), 2: ([152000, 153000], [2, 5]), 4: ([190000], [10])}
    r = C.now_cost(mats, 1, makers, depth)
    assert r["complete"]
    by = {x["item_id"]: x for x in r["reagents"]}
    assert by[1]["cost"] == 4 * 43000 + 6 * 45000          # walks up the listings
    assert by[2]["how"] == "buy" and by[2]["cost"] == 2 * 152000 + 153000
    assert by[3]["how"] == "vendor" and by[3]["cost"] == 40000
    assert r["cost"] == r["per_item"] == sum(x["cost"] for x in r["reagents"])


def test_now_cost_crafts_when_cheaper_and_flags_short():
    mats = [{"item_id": 2, "qty": 2, "how": "craft", "unit_c": 1},
            {"item_id": 5, "qty": 5, "how": "buy", "unit_c": 1}]
    makers = {2: ([{"item_id": 4, "qty": 3, "how": "buy", "unit_c": 1}], 2)}   # makes 2 at a time
    depth = {2: ([900], [9]), 4: ([100], [50]), 5: ([10], [3])}
    r = C.now_cost(mats, 2, makers, depth)
    by = {x["item_id"]: x for x in r["reagents"]}
    assert by[2]["how"] == "craft" and by[2]["cost"] == 300       # one craft, 3 x 100
    assert by[5]["short"] == 2 and by[5]["unit"] is None and not r["complete"]
    assert r["per_item"] == round((300 + 30) / 2)


def test_now_cost_with_nothing_to_buy_is_not_complete():
    assert not C.now_cost([], 1, {}, {})["complete"]
    assert not C.now_cost([{"item_id": 9, "qty": 1, "how": "farm", "unit_c": None}], 1, {}, {})["complete"]
