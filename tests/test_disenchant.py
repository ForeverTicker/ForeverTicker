import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "web"))
import disenchant as D  # noqa: E402


def item(ilvl, q, cls=4, inv="HANDS"):
    return {"item_level": ilvl, "quality": q, "class_id": cls, "meta": {"inventory_type": inv}}


@pytest.mark.parametrize("it,kind", [
    (item(62, 2), "armor"), (item(62, 2, cls=2, inv="WEAPON"), "weapon"),
    (item(62, 3), "rare"), (item(62, 4), "epic"),
    (item(62, 1), None), (item(62, 5), None), (item(30, 2, cls=7, inv="NON_EQUIP"), None),
    (item(30, 2, inv="TABARD"), None), (item(None, 2), None),
])
def test_classify(it, kind):
    assert D.classify(it)[0] == kind


def test_required_level_56_green_gives_2_to_3_greater_eternal():
    # players report it in game; req 56+ greens are item level 61+
    band = D.find_band("armor", 62)
    gee = [o for o in band[2] if o[0] == 16203][0]
    assert (gee[2], gee[3]) == (2, 3)


def test_expected_value_matches_hand_math():
    p = {16204: (1500, 1400), 16203: (9000, 8800), 14344: (30000, 29000)}
    ev = D.evaluate("armor", 62, p, batch=10)["ev_per_de_c"]
    hand = 0.95 * (0.75 * 3.5 * 1500 + 0.20 * 2.5 * 9000 + 0.05 * 1 * 30000)
    assert ev == round(hand)


def test_missing_price_is_reported_not_filled():
    r = D.evaluate("armor", 62, {16204: (1500, 1400)}, batch=10)
    assert set(r["missing_prices"]) == {"Greater Eternal Essence", "Large Brilliant Shard"}


def test_odds_labelled_unconfirmed_until_logged():
    r = D.evaluate("armor", 62, {}, batch=10)
    assert r["odds_source"] == "classic" and "Unconfirmed" in r["table_warning"]
