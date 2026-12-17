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
A learn level already set from Warcraft Wiki or seen in game is kept. Several
recipes with one name (ranks, remakes) are paired with the client's curves in
order when both sides have the same count. Rows dropped: NumSkillUps 0 (never gives a point), gray <= yellow, and skill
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
            "SELECT recipe_id, profession_id, name, skill_source FROM game.recipe ORDER BY recipe_id").fetchall()
        by_name = defaultdict(list)
        for rid, prof, name, src in recipes:
            by_name[(prof, name.lower())].append((rid, src))
        matched, missing, kept_observed, paired, ambiguous = [], [], 0, 0, 0
        for key, group in by_name.items():
            options = sorted(set(curves.get(key, [])), key=lambda o: (o[1], o[3]))
            if not options:
                missing.extend((key[0], key[1]) for _ in group)
                continue
            if len(group) > 1 and len(options) == len(group):
                # Same name, same count on both sides (ranks or remakes): pair them in
                # order, oldest recipe with the lowest curve.
                pairs = list(zip(group, options))
                paired += len(group)
            else:
                if len(options) > 1:
                    ambiguous += len(group)
                pairs = [(g, options[0]) for g in group]
            for (rid, src), curve in pairs:
                if src == "observed":
                    kept_observed += 1
                    continue
                matched.append((rid,) + curve)
        per_prof = defaultdict(lambda: [0, 0])
        for rid, prof, name, src in recipes:
            per_prof[prof][1] += 1
        prof_of = {rid: prof for rid, prof, _, _ in recipes}
        for m in matched:
            per_prof[prof_of[m[0]]][0] += 1
        pname = dict(conn.execute("SELECT profession_id, name FROM game.profession").fetchall())
        print(f"recipes matched: {len(matched):,} of {len(recipes):,} (kept player-confirmed: {kept_observed}, "
              f"same-name recipes paired in order: {paired}, same name but counts differ, lowest curve used: {ambiguous})")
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
                # A learn level from the wiki or seen in game is better than the client's, so keep it.
                "UPDATE game.recipe SET skill_learn = CASE WHEN learn_source IS NULL THEN %s ELSE skill_learn END, "
                "skill_yellow = %s, skill_green = %s, skill_gray = %s, "
                "skill_source = 'client_export' WHERE recipe_id = %s AND skill_source IS DISTINCT FROM 'observed'",
                [(l, y, g, gr, rid) for rid, l, y, g, gr in matched])
        print(f"written: {len(matched):,} recipes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
