"""recipe_watch.py and recipechange.py against a real database built from sql/schema.sql.
Skipped unless FT_TEST_DSN points at such a database (a throwaway one: tables are cleared)."""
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
import recipechange as R  # noqa: E402
import recipe_watch as W  # noqa: E402

DREAMFOIL, ICECAP, VIAL, POT, RID = 13463, 13467, 18256, 13444, 17580
OLD = {DREAMFOIL: 3, ICECAP: 2, VIAL: 1}
NEW = {DREAMFOIL: 2, ICECAP: 1, VIAL: 1}
POST = """<h2>Hotfixes</h2><p><strong>{date}</strong></p><ul><li><strong>Alchemy</strong><ul>
<li>Major Mana Potion now requires 2 Dreamfoil (was 3) and 1 Icecap (was 2).</li></ul></li></ul>"""


@pytest.fixture
def conn():
    with psycopg.connect(DSN) as c:
        c.execute("TRUNCATE game.recipe_change, game.recipe_observed, game.hotfix_line, crowd.recipe_seen, "
                  "crowd.upload, crowd.install, game.recipe_reagent, game.recipe, game.item, game.profession CASCADE")
        c.execute("DELETE FROM ops.feed_state WHERE feed_key = 'recipes-api'")
        c.execute("INSERT INTO game.house (house_id, region, ruleset, faction) VALUES (113, 'us', 'PvP', 'Horde') "
                  "ON CONFLICT DO NOTHING")
        c.execute("INSERT INTO game.profession (profession_id, name) VALUES (171, 'Alchemy')")
        for iid, name in ((DREAMFOIL, "Dreamfoil"), (ICECAP, "Icecap"), (VIAL, "Crystal Vial"), (POT, "Major Mana Potion")):
            c.execute("INSERT INTO game.item (item_id, name, in_forever) VALUES (%s, %s, true)", (iid, name))
        c.execute("INSERT INTO game.recipe (recipe_id, profession_id, name, output_item_id, in_forever) "
                  "VALUES (%s, 171, 'Major Mana Potion', %s, true)", (RID, POT))
        for i, q in OLD.items():
            c.execute("INSERT INTO game.recipe_reagent VALUES (%s, %s, %s)", (RID, i, q))
        yield c
        c.rollback()


def stored(c):
    return {i: q for i, q in c.execute("SELECT item_id, qty FROM game.recipe_reagent WHERE recipe_id = %s", (RID,))}


def floor_report(c, install, reag):
    c.execute("INSERT INTO crowd.install (install_id) VALUES (%s) ON CONFLICT DO NOTHING", (install,))
    up = c.execute("INSERT INTO crowd.upload (install_id, house_id, kind, rows, accepted) "
                   "VALUES (%s, 113, 'recipe', 1, 1) RETURNING upload_id", (install,)).fetchone()[0]
    c.execute("INSERT INTO crowd.recipe_seen (upload_id, install_id, recipe_id, reagents, at) VALUES (%s, %s, %s, %s, now())",
              (up, install, RID, psycopg.types.json.Jsonb([list(x) for x in R.canon(reag)])))


def test_hotfix_announced_then_live_from_the_floor_and_api_cannot_revert(conn, monkeypatch):
    import datetime as dt
    today = dt.date.today().strftime("%B %d, %Y").replace(" 0", " ")
    monkeypatch.setattr(W, "fetch_staff_posts", lambda url: [POST.format(date=today)])
    assert W.check_hotfixes(conn) == 1
    assert W.check_hotfixes(conn) == 0                              # same post: nothing new
    W.update_statuses(conn)
    assert conn.execute("SELECT status, recipe_id FROM game.hotfix_line").fetchone() == ("announced", RID)
    assert stored(conn) == OLD                                      # an announcement changes nothing
    assert W.api_due(conn, 0, False).endswith("not live in our data yet")

    floor_report(conn, "00000000-0000-4000-8000-000000000001", NEW)
    assert R.sync_from_floor(conn) == []                           # one player isn't enough
    floor_report(conn, "00000000-0000-4000-8000-000000000002", NEW)
    assert [c[0] for c in R.sync_from_floor(conn)] == [RID]
    assert stored(conn) == NEW
    assert W.update_statuses(conn)[0][0] == "Major Mana Potion"
    assert conn.execute("SELECT status FROM game.hotfix_line").fetchone()[0] == "live"

    # Blizzard's data still has the old materials: they must not come back
    recipes = [{"id": RID, "name": "Major Mana Potion", "reagents": OLD, "lo": 1, "hi": 1}]
    conn.execute("UPDATE game.recipe SET yield_min = 1, yield_max = 1")
    assert R.sync_from_api(conn, recipes) == []
    assert stored(conn) == NEW
    # Blizzard catches up: override dropped, nothing re-logged
    recipes[0]["reagents"] = NEW
    assert R.sync_from_api(conn, recipes) == []
    assert conn.execute("SELECT count(*) FROM game.recipe_observed").fetchone()[0] == 0
    # a later change straight from Blizzard
    later = {DREAMFOIL: 1, ICECAP: 1, VIAL: 1}
    recipes[0]["reagents"] = later
    assert len(R.sync_from_api(conn, recipes)) == 1 and stored(conn) == later
    log = conn.execute("SELECT source FROM game.recipe_change ORDER BY change_id").fetchall()
    assert [s for (s,) in log] == ["floor", "blizzard"]
