"""gamesync.mark_forever_recipes against a real database built from sql/schema.sql: Season of
Discovery leftovers listed in NOT_IN_FOREVER are hidden, a real Forever recipe with the same
name is not. Skipped unless FT_TEST_DSN points at a throwaway database (tables are cleared)."""
import os
import sys

import pytest

DSN = os.environ.get("FT_TEST_DSN")
if not DSN:
    pytest.skip("FT_TEST_DSN not set", allow_module_level=True)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "web"))
sys.path.insert(0, os.path.join(ROOT, "server"))
import psycopg  # noqa: E402
import gamesync as G  # noqa: E402

VISION, NEXUS, ILLUSION, GEE = 11137, 20725, 16204, 16203


def test_sod_leftovers_hidden_forever_namesake_kept():
    with psycopg.connect(DSN) as c:
        c.execute("TRUNCATE game.recipe_reagent, game.recipe, game.item, game.profession CASCADE")
        c.execute("INSERT INTO game.profession (profession_id, name) VALUES (333, 'Enchanting')")
        for iid, name in ((VISION, "Vision Dust"), (NEXUS, "Nexus Crystal"), (ILLUSION, "Illusion Dust"),
                          (GEE, "Greater Eternal Essence")):
            c.execute("INSERT INTO game.item (item_id, name) VALUES (%s, %s)", (iid, name))
        recipes = {
            1: ("Enchant Bracer - Agility", {VISION: 1}),                          # Forever's: kept
            2: ("Enchant Bracer - Agility", {NEXUS: 2, ILLUSION: 10, GEE: 2}),     # SoD's: hidden
            3: ("Enchant Bracer - Spell Power", {ILLUSION: 20, GEE: 4}),          # SoD only: hidden
            4: ("Enchant Bracer - Greater Spellpower", {GEE: 3, ILLUSION: 9}),    # kept in Forever
        }
        for rid, (name, mats) in recipes.items():
            c.execute("INSERT INTO game.recipe (recipe_id, profession_id, name) VALUES (%s, 333, %s)", (rid, name))
            for iid, q in mats.items():
                c.execute("INSERT INTO game.recipe_reagent VALUES (%s, %s, %s)", (rid, iid, q))
        G.mark_forever_recipes(c)
        shown = {r for r, in c.execute("SELECT recipe_id FROM game.recipe WHERE in_forever")}
        assert shown == {1, 4}
        c.rollback()
