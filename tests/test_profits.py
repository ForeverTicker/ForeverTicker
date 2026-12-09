import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "web"))
import profits as P  # noqa: E402


def craft(name="Thing", prof="Tailoring", item_id=1, cost=10000, market=20000, latest=None, listed=5,
          conf=1.0, rate=0.8, deposit=100, y=1, bop=False, far=False, recipe_id=None):
    return {"profession": prof, "recipe_id": recipe_id or item_id, "name": name, "item_id": item_id,
            "cost_c": cost, "yield": y, "market_c": market, "latest_c": latest, "listed_qty": listed,
            "confidence": conf, "far_above_region": far, "bop": bop, "deposit_c": deposit,
            "sell_rate": rate, "sold_per_day": 3.0}


def test_profit_after_cut():
    e = P.evaluate(craft(cost=10000, market=20000, deposit=300))
    assert e["profit_first_c"] == 19000 - 10000
    assert e["profit_second_c"] == 9000 - 300


@pytest.mark.parametrize("market,ok", [(15790, True), (15788, False)])   # 50s line: floor(m*0.95) - 10000 >= 5000
def test_fifty_silver_minimum(market, ok):
    out = P.rank([craft(market=market, deposit=0)])
    assert bool(out.get("Tailoring", {}).get("ranked")) is ok


def test_sells_at_todays_cheap_end_when_undercut():
    e = P.evaluate(craft(market=20000, latest=16000))
    assert e["sell_c"] == 16000
    e = P.evaluate(craft(market=20000, latest=25000))
    assert e["sell_c"] == 20000                        # never above the market value
    e = P.evaluate(craft(market=20000, latest=16000, listed=0))
    assert e["sell_c"] == 20000                        # nothing listed now: the market value stands


@pytest.mark.parametrize("rate,where", [(0.55, "ranked"), (0.54, "slow"), (None, "unmeasured")])
def test_sell_rate_decides_ranked_slow_or_unmeasured(rate, where):
    p = P.rank([craft(rate=rate)])["Tailoring"]
    assert (len(p["ranked"]), p["slow"], len(p["unmeasured"])) == {
        "ranked": (1, 0, 0), "slow": (0, 1, 0), "unmeasured": (0, 0, 1)}[where]


def test_two_post_chance():
    assert P.within_two_posts(0.55) == pytest.approx(0.7975)


def test_second_post_must_still_profit():
    # 50s+ on the first post, but one lost deposit wipes it out
    assert not P.rank([craft(cost=10000, market=16000, deposit=6000)])


@pytest.mark.parametrize("kw", [{"bop": True}, {"far": True}, {"conf": 0.4}, {"market": None}])
def test_unsellable_or_untrusted_is_left_out(kw):
    assert not P.rank([craft(**kw)])


def test_yield_divides_cost():
    e = P.evaluate(craft(cost=30000, market=20000, y=3))
    assert e["unit_cost_c"] == 10000 and e["profit_first_c"] == 9000


def test_top_n_and_order():
    cs = [craft(name=f"I{i}", item_id=i, market=20000 + i * 100) for i in range(1, 31)]
    r = P.rank(cs)["Tailoring"]["ranked"]
    assert len(r) == P.TOP_N
    assert [e["item_id"] for e in r[:3]] == [30, 29, 28]


def test_one_row_per_item_cheapest_recipe():
    r = P.rank([craft(recipe_id=1, item_id=5, cost=12000), craft(recipe_id=2, item_id=5, cost=9000)])
    assert [e["recipe_id"] for e in r["Tailoring"]["ranked"]] == [2]


def test_professions_kept_apart():
    r = P.rank([craft(prof="Tailoring", item_id=1), craft(prof="Alchemy", item_id=2)])
    assert set(r) == {"Tailoring", "Alchemy"}


def test_craft_needing_farmed_soulbound_mats_is_ranked_on_what_is_bought():
    c = craft()
    c["farm"] = [{"item_id": 12662, "qty": 6, "name": "Demonic Rune"}]   # the player farms these
    r = P.rank([c])["Tailoring"]["ranked"]
    assert len(r) == 1 and r[0]["profit_first_c"] == 9000
