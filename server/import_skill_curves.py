#!/usr/bin/env python3
"""Import recipe skill-up colours from the WoW: Forever client's own data.

Blizzard's API does not publish when a recipe turns yellow, green or gray. The
game client does, in its SkillLineAbility table. Export it (and SpellName, for
the recipe names) for the WoW: Forever build from wago.tools/db2 as CSV, copy
both files to the server, then:

    import_skill_curves.py SkillLineAbility.csv SpellName.csv            # report only
    import_skill_curves.py SkillLineAbility.csv SpellName.csv --apply    # write

What comes from the client:
  yellow = TrivialSkillLineRankLow, gray = TrivialSkillLineRankHigh (exact),
  green  = yellow + (gray - yellow) // 2 (the client's own rule).
What does not: the learn level. MinSkillLineRank is 1 for almost everything,
so it is not the trainer's requirement. Until the addon sees trainers:
  * recipes the client grants automatically (AcquireMethod 1) are learned at 1,
  * a MinSkillLineRank above 1 is used as is,
  * everything else is learned at its yellow level (conservative: no orange
    window, so routes may read a little more expensive than reality).
Rows dropped: NumSkillUps 0 (never gives a point), gray <= yellow, and skill
lines other than the eight crafting professions. Curves a player confirmed in
game (skill_source 'observed') are never overwritten.
"""
import csv
import sys
from collections import defaultdict

import psycopg

DSN = "dbname=forever"
PROFESSIONS = {171, 164, 185, 333, 202, 129, 165, 197}


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if len(args) != 2:
        print(__doc__)
        return 2
    apply = "--apply" in sys.argv
    sla_path, names_path = args

    names = {}
    with open(names_path, encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            names[int(r["ID"])] = (r.get("Name_lang") or "").strip()

    curves = defaultdict(list)          # (profession_id, lower(name)) -> [(learn, yellow, green, gray)]
    dropped = defaultdict(int)
    with open(sla_path, encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            line = int(r["SkillLine"])
            if line not in PROFESSIONS:
                continue
            yellow, gray = int(r["TrivialSkillLineRankLow"]), int(r["TrivialSkillLineRankHigh"])
            name = names.get(int(r["Spell"]), "")
            if not name:
                dropped["no spell name"] += 1
                continue
            if int(r.get("NumSkillUps") or 1) == 0:
                dropped["gives no skill points"] += 1
                continue
            if gray <= yellow:
                dropped["gray not above yellow"] += 1
                continue
            green = yellow + (gray - yellow) // 2
            minrank = int(r["MinSkillLineRank"] or 1)
            if int(r.get("AcquireMethod") or 0) == 1:
                learn = 1
            elif minrank > 1:
                learn = min(minrank, yellow)
            else:
                learn = yellow
            curves[(line, name.lower())].append((learn, yellow, green, gray))
    print(f"client curves for crafting recipes: {sum(len(v) for v in curves.values()):,}")
    for k, n in sorted(dropped.items()):
        print(f"  dropped ({k}): {n:,}")

    with psycopg.connect(DSN) as conn:
        recipes = conn.execute(
            "SELECT recipe_id, profession_id, name, skill_source FROM game.recipe").fetchall()
        matched, missing, kept_observed, ambiguous = [], [], 0, 0
        for rid, prof, name, src in recipes:
            options = curves.get((prof, name.lower()))
            if not options:
                missing.append((prof, name))
                continue
            if src == "observed":
                kept_observed += 1
                continue
            if len(set(options)) > 1:
                ambiguous += 1
            # Several client rows with one name (ranks or duplicates): take the lowest yellow.
            matched.append((rid,) + min(options, key=lambda o: (o[1], o[3])))
        per_prof = defaultdict(lambda: [0, 0])
        for rid, prof, name, src in recipes:
            per_prof[prof][1] += 1
        prof_of = {rid: prof for rid, prof, _, _ in recipes}
        for m in matched:
            per_prof[prof_of[m[0]]][0] += 1
        pname = dict(conn.execute("SELECT profession_id, name FROM game.profession").fetchall())
        print(f"recipes matched: {len(matched):,} of {len(recipes):,}"
              f" (kept player-confirmed: {kept_observed}, name used by several client rows: {ambiguous})")
        for prof, (m, t) in sorted(per_prof.items(), key=lambda kv: pname.get(kv[0], "")):
            print(f"  {pname.get(prof, prof):15} {m:4} of {t:4}")
        if missing:
            print("examples not in the client file:", "; ".join(n for _, n in missing[:8]))
        if len(matched) < 0.25 * len(recipes):
            print("under 25% matched: wrong build or file? Nothing written.")
            return 1
        if not apply:
            print("report only; add --apply to write")
            return 0
        with conn.transaction():
            conn.cursor().executemany(
                "UPDATE game.recipe SET skill_learn = %s, skill_yellow = %s, skill_green = %s, skill_gray = %s, "
                "skill_source = 'client_export' WHERE recipe_id = %s AND skill_source IS DISTINCT FROM 'observed'",
                [(l, y, g, gr, rid) for rid, l, y, g, gr in matched])
        print(f"written: {len(matched):,} recipes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
