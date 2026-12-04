#!/usr/bin/env python3
import os
import os as _os_here
_HERE = _os_here.path.dirname(_os_here.path.abspath(__file__))
import sqlite3
from pathlib import Path
import api
from forever_data import SOD_CATEGORY
from sync_forever_catalog import rebuild_recipes_from_master

def main():
    conn = api.get_db()
    conn.row_factory = sqlite3.Row

    baks = sorted(Path(os.path.join(_HERE, "backups")).glob("foreverticker_pre_blizz_sync_*.db"))
    skill_map = {}

    if baks:
        bconn = sqlite3.connect(str(baks[0]))
        bconn.row_factory = sqlite3.Row
        for r in bconn.execute("SELECT lower(name) AS n, lower(profession) AS p, skill FROM recipes WHERE skill > 0"):
            skill_map[(r["n"], r["p"])] = int(r["skill"])
        bconn.close()

    for r in conn.execute("SELECT lower(name) AS n, skill FROM enchants WHERE skill > 0"):
        skill_map.setdefault((r["n"], "enchanting"), int(r["skill"]))

    updated = 0
    conn.execute(
        """
        UPDATE master_recipes
        SET learn_skill = 1, yellow_skill = 1, green_skill = 1, gray_skill = 1
        WHERE UPPER(COALESCE(category, '')) = ?
        """,
        (SOD_CATEGORY,),
    )
    rows = conn.execute(
        "SELECT recipe_id, name, profession FROM master_recipes WHERE UPPER(COALESCE(category, '')) != ?",
        (SOD_CATEGORY,),
    ).fetchall()
    for r in rows:
        key = (r["name"].lower(), r["profession"].lower())
        learn = skill_map.get(key)
        if learn is None:
            continue
        yellow = min(300, learn + (15 if learn < 250 else 10))
        green = min(305, yellow + 10)
        gray = min(315, green + 15)
        conn.execute(
            """
            UPDATE master_recipes
            SET learn_skill = ?, yellow_skill = ?, green_skill = ?, gray_skill = ?
            WHERE recipe_id = ?
            """,
            (learn, yellow, green, gray, r["recipe_id"]),
        )
        updated += 1

    rebuild_recipes_from_master(conn, commit=False)
    conn.commit()
    print(f"Backfilled skill brackets for {updated} recipes across master_recipes & recipes.")
    for r in conn.execute("""
        SELECT profession, COUNT(*) AS cnt, MIN(learn_skill) AS min_s, MAX(learn_skill) AS max_s
        FROM master_recipes
        WHERE gray_skill > 1
        GROUP BY profession
        ORDER BY profession
    """):
        print(f"  {r['profession']:15s}: {r['cnt']:3d} leveled recipes (skill {r['min_s']}..{r['max_s']})")
    conn.close()

if __name__ == "__main__":
    main()
