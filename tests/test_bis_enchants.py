"""Which enchants each role should buy.

The Enchant Costs page lists ~170 Forever enchants with live material costs and nothing to say
which of them anyone wants. These tests guard the two ways that layer can go quietly wrong: a
name that does not match the enchant list (the tag never appears and nobody notices), and a
Classic assumption leaking in where Forever differs.
"""

import bis_enchants as b


def test_every_pick_is_a_plausible_enchant_name():
    for (slot, role), picks in b.BIS.items():
        assert role in b.ROLES, f"{slot}/{role}: unknown role"
        assert picks, f"{slot}/{role} has no picks; leave the key out instead"
        for name, why in picks:
            assert name.startswith("Enchant "), f"{name!r} is not a full enchant name"
            assert f" {slot} - " in name, f"{name!r} does not name its own slot ({slot})"
            assert why and len(why) < 120, f"{name!r} needs a short reason"


def test_no_duplicate_picks_within_a_slot_and_role():
    for key, picks in b.BIS.items():
        names = [n for n, _ in picks]
        assert len(names) == len(set(names)), f"{key} lists the same enchant twice"


def test_for_enchant_ranks_the_pick_first():
    got = b.for_enchant("Enchant Weapon - Crusader")
    roles = {d["role"]: d for d in got}
    assert roles["melee"]["rank"] == 1
    assert roles["tank"]["rank"] == 1
    assert roles["pvp"]["rank"] == 1
    assert got[0]["rank"] == 1, "picks sort before alternatives"


def test_an_alternative_keeps_its_rank():
    """Superior Stamina is the PvP pick and the tank's second choice."""
    got = {d["role"]: d["rank"] for d in b.for_enchant("Enchant Bracer - Superior Stamina")}
    assert got["pvp"] == 1
    assert got["tank"] == 2


def test_an_enchant_nobody_wants_has_no_roles():
    for name in ("Enchant Bracer - Minor Stamina", "Enchant Gloves - Fishing",
                 "Enchant Cloak - Minor Resistance", "Enchant Chest - Inferior Stamina"):
        assert b.for_enchant(name) == [], f"{name} should not be anyone's pick"


def test_junk_names_are_handled():
    for value in (None, "", "   ", "Enchant Nothing - Nowhere"):
        assert b.for_enchant(value) == []
    assert b.for_enchant("  enchant weapon - crusader  "), "matching ignores case and space"


def test_forever_only_slots_are_covered():
    """Classic has no necklace or off-hand enchants, so a ported Classic list would miss them."""
    for slot in ("Necklace", "Off-Hand"):
        roles = {r for (s, r) in b.BIS if s == slot}
        assert roles, f"{slot} is a Forever slot with no picks"


def test_forever_specific_enchants_are_used_where_they_win():
    """These do not exist in Classic. If the table were ported from a Classic guide they would
    all be absent, so their presence is the check that it was not."""
    named = b.all_named()
    for name in ("Enchant 2H Weapon - Spellblasting",
                 "Enchant 2H Weapon - Mighty Healing Power",
                 "Enchant Bracer - Greater Spellpower",
                 "Enchant Chest - Major Stamina",
                 "Enchant Chest - Major Intellect",
                 "Enchant Shield - Excellent Stamina",
                 "Enchant Necklace - Spell Power"):
        assert name in named, f"{name} is a Forever enchant that should be someone's pick"


def test_pvp_picks_favour_survivability():
    """Every Forever PvP source puts stamina, health and movement first."""
    pvp = {slot: [n for n, _ in picks] for (slot, role), picks in b.BIS.items() if role == "pvp"}
    assert "Stamina" in pvp["Chest"][0]
    assert "Stamina" in pvp["Bracer"][0]
    assert "Stamina" in pvp["Shield"][0]
    assert "Speed" in pvp["Boots"][0]


def test_every_role_is_reachable_from_some_slot():
    covered = {role for (_, role) in b.BIS}
    assert covered == set(b.ROLES), f"no picks at all for {set(b.ROLES) - covered}"


def test_labels_exist_for_every_role():
    for role in b.ROLES:
        assert b.ROLE_LABELS.get(role), f"{role} has no display label"


# ------------------------------------------------------------------ the API field

def test_enchants_endpoint_carries_the_bis_field(db):
    """The page filters on `bis`, so a missing field silently shows every enchant as unranked.

    The endpoint is memoised and `db` is shared, so this puts both back afterwards rather than
    leaving a two-row enchant list and a poisoned cache for whatever runs next.
    """
    import api
    from conftest import HOUSE

    saved = [tuple(r) for r in db.execute(
        "SELECT name, slot, skill, reagents_json, note FROM enchants")]
    try:
        with api._cache_lock:
            api._cache.clear()
        db.execute("DELETE FROM enchants")
        db.executemany(
            "INSERT INTO enchants (name, slot, skill, reagents_json, note) VALUES (?, ?, ?, '[]', '')",
            [("Enchant Weapon - Crusader", "Weapon", 300),
             ("Enchant Bracer - Minor Stamina", "Bracer", 1)])
        db.commit()

        rows = {r["name"]: r for r in api.list_enchants(HOUSE, False)}
        assert rows["Enchant Weapon - Crusader"]["bis"], "Crusader is a pick for several roles"
        assert rows["Enchant Bracer - Minor Stamina"]["bis"] == [], "nobody wants Minor Stamina"
    finally:
        db.execute("DELETE FROM enchants")
        db.executemany(
            "INSERT INTO enchants (name, slot, skill, reagents_json, note) VALUES (?, ?, ?, ?, ?)", saved)
        db.commit()
        with api._cache_lock:
            api._cache.clear()
