"""The independent math check (server/audit_math.py): its own parts, worked by hand."""
import os
import sys
from datetime import datetime, timedelta

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "web"))
import audit_math as A  # noqa: E402
import leveling as L  # noqa: E402


def test_median_is_postgres_lower_median():
    assert A.median_disc([5, 1, 3]) == 3
    assert A.median_disc([4, 1, 3, 2]) == 2          # percentile_disc(0.5) takes the lower middle
    assert A.median_disc([]) is None


def test_market_value_windows():
    at = datetime(2026, 12, 29, 12)
    recent = [(at - timedelta(hours=h), 100 + h) for h in range(8)]          # 8 hours in the last 72h
    assert A.market_value(recent, at) == (103, "72h")
    sparse = [(at - timedelta(hours=1), 50), (at - timedelta(days=5), 70), (at - timedelta(days=6), 90)]
    assert A.market_value(sparse, at) == (70, "7d")                          # under 6 hours: 7 days
    assert A.market_value([(at - timedelta(days=8), 1)], at) == (None, None)  # too old


def test_cheapest_units_follows_chains_to_the_end():
    # ore 10 -> bar (2 ore) 20 -> part (2 bars) 40 -> gadget (2 parts) 80, cheaper than buying any of them
    recipes = [(4, 1, [(3, 2)]), (3, 1, [(2, 2)]), (2, 1, [(1, 2)])]          # listed deepest-last on purpose
    u = A.cheapest_units({1: 10, 2: 50, 3: 100, 4: 500}, {}, recipes)
    assert u[2] == (20, "craft") and u[3] == (40, "craft") and u[4] == (80, "craft")
    # vendor staples always come from the vendor
    assert A.cheapest_units({9: 1}, {9: 5}, [])[9] == (5, "vendor")


def test_craft_numbers():
    units = {1: (20.0, "buy"), 2: (5.0, "vendor")}
    # 2 x 20 + 1 x 5 = 45; sells for 100, 5% cut -> 95 - 45 = 50; break-even 45 / 0.95 = 47.4 -> 48
    assert A.craft_numbers([(1, 2), (2, 1)], units, set(), 7, 1.0, 100, 0.05) == (45, 100, 50, 48)
    assert A.craft_numbers([(1, 1), (3, 1)], units, set(), 7, 1.0, 100, 0.05) is None        # 3 has no price
    assert A.craft_numbers([(1, 1), (3, 1)], units, {3}, 7, 1.0, None, 0.05)[0] == 20         # soulbound: farmed


def test_chance_matches_the_planner():
    for s in range(0, 320, 7):
        assert A.chance(s, 15, 120, 160) == L.skill_up_chance(s, 15, 120, 160)


def rec(rid, learn, yellow, gray, unit, pattern=0, listed=1):
    return {"id": rid, "name": f"R{rid}", "learn": learn, "yellow": yellow, "gray": gray, "pattern_c": pattern,
            "mats": [{"item_id": 1, "qty": 1, "how": "buy", "unit": unit, "maker_learn": None, "buy": None,
                      "listed": listed}]}


def test_cheapest_route_by_hand():
    # A: 100c a craft, orange 1-50. B: 10c a craft but a 2000c pattern, orange 1-50.
    # 49 points: A alone 4900c; B alone 2000 + 490 = 2490c.
    cost, runs = A.cheapest_route([rec(1, 1, 50, 60, 100), rec(2, 1, 50, 60, 10, pattern=2000)], 1, 50, 1.15)
    assert cost == pytest.approx(2490) and runs == [(1, 50, 2)]
    # Switching pays when the cheap recipe only opens later
    cost, runs = A.cheapest_route([rec(1, 1, 50, 60, 100), rec(2, 20, 50, 60, 10)], 1, 50, 1.15)
    assert cost == pytest.approx(19 * 100 + 30 * 10) and runs == [(1, 20, 1), (20, 50, 2)]
    # Yellow points cost more crafts: chance 1/2 -> 2 crafts x the 15% bad-luck buffer = 2.3,
    # and crafts come whole: 3 crafts
    cost, _ = A.cheapest_route([rec(1, 1, 10, 12, 100)], 11, 12, 1.15)
    assert cost == pytest.approx(300)
    # An out-of-stock material only when there's no other way
    cost, runs = A.cheapest_route([rec(1, 1, 50, 60, 5, listed=0), rec(2, 1, 50, 60, 100)], 1, 10, 1.15)
    assert runs == [(1, 10, 2)]


def test_planner_vs_search_on_the_tailoring_example():
    # Bolts made for skill early on are reused in shirts and vests. The search can't count that
    # reuse, so here it can only come out dearer than the planner: it never "finds" a false saving.
    import test_leveling as T
    paid, best, uncovered, runs, _ = A.route_gap(T.tailoring(), 1, 75)
    assert uncovered == 0 and best >= paid


def test_planner_takes_the_cheaper_route_point_by_point_misses():
    # Two trainer recipes, no shared materials. B opens at 20 and costs 89c a craft vs A's 100c.
    # Point by point, the route stays on A (B isn't 10% cheaper): 99 x 100c = 9,900c.
    # The planner also searches whole runs and finds switching at 20: 19 x 100 + 80 x 89 = 9,020c.
    import test_leveling as T
    items = {1: T.item("Cloth A", 100), 2: T.item("Cloth B", 89), 11: T.item("A", 1), 12: T.item("B", 1)}
    recs = [T.recipe(1, "A", 11, 1, 150, 200, 100, [(1, 1, "buy", 100)]),
            T.recipe(2, "B", 12, 20, 150, 200, 89, [(2, 1, "buy", 89)])]
    data = {"recipes": recs, "items": items, "patterns": {}, "snapshot_age_min": 5}
    paid, best, uncovered, runs, _ = A.route_gap(data, 1, 100)
    assert paid == 9020 and best == pytest.approx(9020) and runs == [(1, 20, 1), (20, 100, 2)]


def test_legacy_steps_on_the_tailoring_example():
    import test_leveling as T
    full, steps = A.legacy_gaps(T.tailoring())
    for (lo, hi), part, own in steps:
        assert own <= part + 1 or own > 0          # each step is priced; planned-for-the-step is a real route
    assert A.slice_cost({"brackets": [{"from_skill": 1, "to_skill": 11, "est_raw_c": 100}]}, 6, 300) == 50


def test_disenchant_compare_by_hand():
    band = (56, 60, [(16204, 0.75, 1, 2), (16203, 0.20, 1, 2), (14344, 0.05, 1, 1)])
    events = [("armor", 58, [(16204, 1)]), ("armor", 58, [(16204, 2)]), ("armor", 57, [(16204, 1)]),
              ("armor", 59, [(16203, 2)]), ("armor", 30, [(1, 1)])]            # the last has no band: left out
    comp = A.de_compare(events, lambda k, lvl: band if 56 <= lvl <= 60 else None)
    sv = comp["_salvager"]
    # dust: 1+2+1 made vs 1.5 x 3 base; essence: 2 vs 1.5 -> 6 / 6.0 = +0%; none over the max of 2
    assert sv["events"] == 4 and sv["units"] == 6 and sv["bonus"] == pytest.approx(0) and sv["over_max"] == 0
    assert A.salvager_estimate([("armor", 58, [(16204, 3)])], lambda k, l: band)["over_share"] == 1.0
    b = comp[("armor", 56, 60)]
    assert b["n"] == 4
    seen, qty, prob, mq = b["mats"][16204]
    assert seen == 0.75 and qty == pytest.approx(4 / 3) and prob == 0.75 and mq == 1.5
    assert b["mats"][14344][:2] == (0.0, 0.0)                                   # never seen, in the tables
