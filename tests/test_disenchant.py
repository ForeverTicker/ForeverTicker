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


def test_salvager_adds_15_percent_dust_and_essence_not_shards():
    p = {16204: (1500, 1400), 16203: (9000, 8800), 14344: (30000, 29000)}
    base = D.evaluate("armor", 62, p, batch=10)
    salv = D.evaluate("armor", 62, p, batch=10, salvager=True)
    boosted_ev = 0.95 * (0.75 * 3.5 * 1500 + 0.20 * 2.5 * 9000)
    assert abs((salv["ev_per_de_c"] - base["ev_per_de_c"]) - boosted_ev * 0.15) <= 1
    out = {o["item_id"]: o for o in salv["outcomes"]}
    assert abs(out[16204]["avg_qty"] - 3.5 * 1.15) < 0.006 and out[16204]["net_c"] == round(1500 * 0.95)
    assert abs(out[16203]["avg_qty"] - 2.5 * 1.15) < 0.006 and out[16203]["salvager_bonus"]
    assert out[14344]["avg_qty"] == 1 and not out[14344]["salvager_bonus"]
    assert salv["safe_max_buy_c"] > base["safe_max_buy_c"]


def test_required_level_bands():
    assert D.req_band(61, 65) == (56, 60)
    t = D.table_json()["kinds"]["armor"]
    assert any(b["req_min"] == 56 and b["ilvl_min"] == 61 for b in t)


def test_players_results_blend_into_the_odds():
    import disenchant as D
    malleable = 999001
    rows = [(1, [[20725, 1], [malleable, 2]], "a", 70, 4, 4, {"inventory_type": "CHEST"})] * 30 \
        + [(2, [[16204, 99]], "b", 58, 2, 4, {"inventory_type": "CHEST"})]           # impossible: dropped
    obs = D.load_observations(rows, {malleable: "Malleable Essence"})
    band = D.find_band("epic", 70)
    b = obs["bands"][("epic", band[0])]
    assert b["n"] == 30                                      # every one of a tester's results counts
    keep_cap = D.MAX_EVENTS_PER_CONTRIBUTOR
    try:
        D.MAX_EVENTS_PER_CONTRIBUTOR = 25                    # the cap can be turned back on
        assert D.load_observations(rows)["bands"][("epic", band[0])]["n"] == 25
    finally:
        D.MAX_EVENTS_PER_CONTRIBUTOR = keep_cap
    assert obs["rejected"] == 1 and obs["forever_mats"] == {malleable}
    keep = dict(D._OBS)
    try:
        D._OBS.update(obs)
        m = D.band_model("epic", 70)
        assert m["n"] == 30 and m["source"] == "blended"
        assert malleable in D.model_mat_ids("epic", 70)       # Forever's own material is priced and valued
        assert D.mat_name(malleable) == "Malleable Essence"
    finally:
        D._OBS.clear(); D._OBS.update(keep)



def test_salvager_learns_from_results_logged_at_a_salvager():
    import disenchant as D
    # 40 results at a Salvager, 46-50 green armor: Dream Dust 3 each, vs 1-2 (1.5) on the table
    rows = [(1, [[11176, 3]], f"i{k % 2}", 48, 2, 4, {"inventory_type": "CHEST"}) for k in range(40)]
    keep, keep_s = dict(D._OBS), dict(D._OBS_SALV)
    try:
        D._OBS_SALV.update(D.load_observations(rows))
        D._OBS_SALV["bonus"], D._OBS_SALV["bonus_n"] = D.salvager_bonus_measured(D._OBS_SALV)
        assert D._OBS_SALV["bonus_n"] == 40 and abs(D.salvager_bonus() - 1.0) < 1e-9     # 3 vs 1.5: +100%
        p = {11176: (1000, 1000)}
        plain = D.evaluate("armor", 48, p, batch=10)
        salv = D.evaluate("armor", 48, p, batch=10, salvager=True)
        assert plain["observed_n"] == 0 and salv["observed_n"] == 40        # the plain odds don't use them
        dust = {o["item_id"]: o for o in salv["outcomes"]}[11176]
        assert 2.9 < dust["avg_qty"] <= 3.0        # mostly the logged 3s (and the table x2 for the rest)
        assert "at an Arcane Salvager" in salv["odds_label"]
    finally:
        D._OBS.clear(); D._OBS.update(keep); D._OBS_SALV.clear(); D._OBS_SALV.update(keep_s)


def test_salvager_bonus_reaches_the_labels():
    """The page fills both Salvager checkboxes from these: with no measured bonus, the 15% fallback."""
    t = D.table_json()
    assert t["salvager_dust_bonus"] == D.salvager_bonus() and "salvager_bonus_measured_n" in t
    res = D.evaluate("armor", 62, {16204: (1500, 1400)}, batch=10)
    assert res["salvager_bonus_now"] == D.salvager_bonus() and res["salvager_bonus"] == 0
