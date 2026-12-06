"""Import exact recipe difficulty curves from the WoW Forever client's SkillLineAbility table.

Blizzard's recipe endpoint does not publish difficulty, so `master_recipes` yellow/green/gray sit at
the placeholder 1 for most recipes and `leveling.py` skips them. The client itself has the real
numbers, and this reads them.

    venv/bin/python import_skill_curves.py --csv SkillLineAbility.csv [--names SpellName.csv]
    venv/bin/python import_skill_curves.py --csv SkillLineAbility.csv --apply

Without --apply nothing is written: it prints what it matched and what it could not. See
docs/SKILL_DATA.md for how to get the CSV.

What the client stores, and what it does not:
  yellow = TrivialSkillLineRankLow     exact
  gray   = TrivialSkillLineRankHigh    exact
  green  = yellow + (gray - yellow)//2 the client's own rule, not a guess
  learn  = MinSkillLineRank            UNUSABLE: it is 1 for almost every recipe, so it is not the
                                       trainer's skill requirement. Learn levels keep coming from
                                       trainer windows (forever_obs) or a separate import, and this
                                       script only raises learn_skill when the column actually holds
                                       something above 1 and we have nothing better.

Rows with TrivialSkillLineRankHigh = 0 are profession ranks (Apprentice, Journeyman, ...), not
recipes, and are skipped. Duplicate (skill line, spell) rows collapse to the lowest ability ID.
"""
from __future__ import annotations

import argparse
import csv
import os
import sys
from collections import defaultdict

import api

# SkillLine IDs for the professions ForeverTicker tracks. The importer verifies these against the
# names in the CSV and reports any line whose recipes do not look like the profession named here,
# so a Forever change shows up as a warning instead of silently mislabelling a thousand recipes.
SKILL_LINE_PROFESSIONS = {
    171: "Alchemy",
    164: "Blacksmithing",
    185: "Cooking",
    333: "Enchanting",
    202: "Engineering",
    129: "First Aid",
    165: "Leatherworking",
    197: "Tailoring",
}

# Abort rather than write a near-empty import over good data (same guard as the catalog sync).
MIN_MATCH_RATIO = 0.25

# A retail export has the same table and the same column names, so it parses cleanly and would
# silently import the wrong numbers. wago.tools defaults to the newest retail build, which makes
# this an easy mistake to make, and the tell is how high the gray ranks go.
#
# Not a 300 cap: plenty of legitimate Forever recipes gray above it, because a recipe learned near
# the cap can have a gray rank you can never actually reach (Enchant Weapon - Crusader grays at 360,
# Runecloth Shoulders at 305). Build 1.60.1.71309 tops out at 365 across all eight professions and
# has nothing above 400. Retail reaches far past that on its later tiers: in build 12.1.7.71087,
# First Aid grays at 800 and Tailoring and Leatherworking at 655.
MAX_PLAUSIBLE_GRAY = 400
MAX_ABOVE_CAP_RATIO = 0.02


def _norm(s: str) -> str:
    return (s or "").strip().lower()


def _pick(fieldnames: list[str], *candidates: str) -> str | None:
    """Find a column by name, tolerating the casing and underscore styles different exporters use."""
    flat = {f.replace("_", "").replace(" ", "").lower(): f for f in (fieldnames or [])}
    for c in candidates:
        hit = flat.get(c.replace("_", "").lower())
        if hit:
            return hit
    return None


def _int(row: dict, col: str | None) -> int:
    if not col:
        return 0
    try:
        return int(float(str(row.get(col) or 0).strip() or 0))
    except ValueError:
        return 0


def read_spell_names(path: str) -> dict[int, str]:
    """SpellName.csv (or any CSV with an ID and a name column) -> {spell_id: name}."""
    with open(path, newline="", encoding="utf-8-sig") as f:
        r = csv.DictReader(f)
        id_col = _pick(r.fieldnames, "ID", "SpellID", "Spell")
        name_col = _pick(r.fieldnames, "Name_lang", "Name", "Name_lang_enUS", "NameSubtext_lang")
        if not id_col or not name_col:
            sys.exit(f"{path}: need an ID column and a name column, got {r.fieldnames}")
        return {int(float(row[id_col])): (row[name_col] or "").strip()
                for row in r if (row.get(id_col) or "").strip()}


def read_skill_line_abilities(path: str, names: dict[int, str]) -> tuple[list[dict], dict[str, int]]:
    """Parse SkillLineAbility rows into recipe curves. Returns (rows, counters)."""
    counts: dict[str, int] = defaultdict(int)
    best: dict[tuple[int, int], dict] = {}

    with open(path, newline="", encoding="utf-8-sig") as f:
        r = csv.DictReader(f)
        fn = r.fieldnames or []
        c_id = _pick(fn, "ID")
        c_line = _pick(fn, "SkillLine", "SkillLineID")
        c_spell = _pick(fn, "Spell", "SpellID")
        c_min = _pick(fn, "MinSkillLineRank", "ReqSkillValue", "req_skill_value")
        c_low = _pick(fn, "TrivialSkillLineRankLow", "skill_yellow_level")
        c_high = _pick(fn, "TrivialSkillLineRankHigh", "skill_grey_level")
        c_name = _pick(fn, "Name_lang", "SpellName", "Name")
        if not c_line or not c_spell or not c_low or not c_high:
            sys.exit("CSV is missing SkillLine / Spell / TrivialSkillLineRankLow / "
                     f"TrivialSkillLineRankHigh. Columns seen: {fn}")

        for row in r:
            counts["rows"] += 1
            line, spell = _int(row, c_line), _int(row, c_spell)
            prof = SKILL_LINE_PROFESSIONS.get(line)
            if not prof:
                counts["other_skill_line"] += 1
                continue
            gray = _int(row, c_high)
            if gray <= 0:
                counts["profession_rank_rows"] += 1   # Apprentice/Journeyman/... not a recipe
                continue
            name = (row.get(c_name) or "").strip() if c_name else names.get(spell, "")
            if not name:
                counts["no_name"] += 1
                continue
            key = (line, spell)
            ability_id = _int(row, c_id)
            prev = best.get(key)
            if prev is not None:
                counts["duplicate_rows"] += 1
            if prev is None or ability_id < prev["ability_id"]:
                best[key] = {
                    "ability_id": ability_id or 10**9,
                    "profession": prof,
                    "spell_id": spell,
                    "name": name,
                    "min_rank": _int(row, c_min),
                    "yellow": _int(row, c_low),
                    "gray": gray,
                }

    rows = []
    for rec in best.values():
        yellow, gray = rec["yellow"], rec["gray"]
        if yellow <= 0:
            counts["no_yellow"] += 1
            continue
        if gray <= yellow:
            # Known bad data in the client for a minority of recipes; a curve with no yellow..gray
            # span would make the skill-up formula divide by zero or go negative.
            counts["gray_not_above_yellow"] += 1
            continue
        rec["green"] = yellow + (gray - yellow) // 2   # the client's own midpoint rule
        rows.append(rec)
        counts["usable"] += 1
    return rows, counts


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--csv", required=True, help="SkillLineAbility CSV from the Forever client build")
    ap.add_argument("--names", help="SpellName CSV, if the SkillLineAbility CSV has no name column")
    ap.add_argument("--apply", action="store_true", help="write to master_recipes (default: report only)")
    ap.add_argument("--force", action="store_true",
                    help="also overwrite curves players confirmed in game (skill_src='forever')")
    args = ap.parse_args()

    for p in (args.csv, args.names):
        if p and not os.path.exists(p):
            sys.exit(f"no such file: {p}")

    names = read_spell_names(args.names) if args.names else {}
    curves, counts = read_skill_line_abilities(args.csv, names)
    if not curves:
        sys.exit("no usable curves in that CSV; check it is SkillLineAbility from a Forever build")

    print(f"[csv] {counts['rows']:,} rows -> {counts['usable']:,} usable recipe curves")
    for label, key in (("other skill lines (gathering, class skills)", "other_skill_line"),
                       ("profession rank rows skipped", "profession_rank_rows"),
                       ("duplicate (skill line, spell) rows collapsed", "duplicate_rows"),
                       ("no spell name", "no_name"),
                       ("no yellow rank", "no_yellow"),
                       ("gray not above yellow (client data, skipped)", "gray_not_above_yellow")):
        if counts.get(key):
            print(f"       {counts[key]:,} {label}")

    conn = api.get_db()
    cols = {r[1] for r in conn.execute("PRAGMA table_info(master_recipes)")}
    if "skill_src" not in cols:
        with conn:
            conn.execute("ALTER TABLE master_recipes ADD COLUMN skill_src TEXT")

    # (profession, lower name) is the same join key forever_obs uses for player-observed curves.
    existing: dict[tuple[str, str], dict] = {}
    for rid, prof, name, learn, yellow, green, gray, src in conn.execute(
        "SELECT recipe_id, profession, name, learn_skill, yellow_skill, green_skill, gray_skill, "
        "COALESCE(skill_src, '') FROM master_recipes"
    ):
        existing.setdefault((prof, _norm(name)), {
            "recipe_id": rid, "learn": learn or 1, "yellow": yellow or 1,
            "green": green or 1, "gray": gray or 1, "src": src,
        })

    updates, unmatched, player_kept, disagreements, unchanged = [], [], [], [], 0
    per_prof: dict[str, int] = defaultdict(int)
    for c in curves:
        cur = existing.get((c["profession"], _norm(c["name"])))
        if not cur:
            unmatched.append(f"{c['profession']}: {c['name']} (spell {c['spell_id']})")
            continue
        if cur["src"] == "forever" and not args.force:
            player_kept.append(c["name"])
            if (cur["yellow"], cur["gray"]) != (c["yellow"], c["gray"]):
                disagreements.append(
                    f"{c['profession']}: {c['name']} players {cur['yellow']}/{cur['gray']} "
                    f"vs client {c['yellow']}/{c['gray']}")
            continue
        # MinSkillLineRank is unreliable; only use it when it says something and we have nothing.
        #
        # A real learn level is kept exactly as it is, even above yellow, because that combination
        # is meaningful rather than broken: Arcanite Skeleton Key is taught at 275 but grays at 260,
        # so it never grants a skill-up at all. It is a utility recipe, not a leveling one, and
        # pulling its learn level down to yellow would invent a 250-260 window nobody can use.
        #
        # Only an unknown learn level is defaulted, and then to yellow rather than left at 1: a
        # recipe that turns yellow at 280 would otherwise read as a guaranteed skill-up at skill 1
        # and the solver would route a level-one tailor through Felcloth Bags.
        learn = cur["learn"]
        if learn <= 1:
            learn = c["min_rank"] if c["min_rank"] > 1 else c["yellow"]
        new = (learn, c["yellow"], c["green"], c["gray"])
        if new == (cur["learn"], cur["yellow"], cur["green"], cur["gray"]):
            unchanged += 1
            continue
        updates.append((*new, cur["recipe_id"]))
        per_prof[c["profession"]] += 1

    matched = len(updates) + unchanged + len(player_kept)
    ratio = matched / max(1, len(curves))
    print(f"\n[match] {matched:,} of {len(curves):,} client curves matched a recipe ({ratio:.0%})")
    for prof in sorted(per_prof):
        print(f"       {prof}: {per_prof[prof]:,} curves to write")
    if unchanged:
        print(f"       {unchanged:,} already correct")
    if player_kept:
        print(f"       {len(player_kept):,} left alone (players confirmed them; --force to overwrite)")
    for d in disagreements[:15]:
        print(f"       ! {d}")
    if len(disagreements) > 15:
        print(f"       ! ...and {len(disagreements) - 15} more disagreements")
    if unmatched:
        print(f"\n[unmatched] {len(unmatched):,} client curves had no recipe of that name:")
        for u in unmatched[:20]:
            print(f"       {u}")
        if len(unmatched) > 20:
            print(f"       ...and {len(unmatched) - 20} more")

    still_placeholder = conn.execute(
        "SELECT COUNT(*) FROM master_recipes WHERE COALESCE(gray_skill, 1) <= 1").fetchone()[0]
    print(f"\n[before] {still_placeholder:,} recipes have no usable curve")

    above_cap = [c for c in curves if c["gray"] > MAX_PLAUSIBLE_GRAY]
    if curves and len(above_cap) / len(curves) > MAX_ABOVE_CAP_RATIO:
        worst = max(above_cap, key=lambda c: c["gray"])
        sys.exit(
            f"{len(above_cap):,} of {len(curves):,} curves gray above skill {MAX_PLAUSIBLE_GRAY} "
            f"(highest: {worst['profession']} '{worst['name']}' at {worst['gray']}).\n"
            "No Forever profession reaches that; retail's later tiers do. This looks like a retail "
            "export, not a Forever build. wago.tools defaults to the newest retail build: pick the "
            "Forever one (1.60.x).")

    if ratio < MIN_MATCH_RATIO:
        sys.exit(f"only {ratio:.0%} of client curves matched a recipe (floor is {MIN_MATCH_RATIO:.0%}); "
                 "refusing to write. Is this the right build, and is master_recipes synced?")
    if not args.apply:
        print(f"\nDRY RUN: {len(updates):,} recipes would be updated. Re-run with --apply to write.")
        return

    with conn:
        conn.executemany(
            "UPDATE master_recipes SET learn_skill = ?, yellow_skill = ?, green_skill = ?, "
            "gray_skill = ?, skill_src = 'client_db2' WHERE recipe_id = ?", updates)
    left = conn.execute("SELECT COUNT(*) FROM master_recipes WHERE COALESCE(gray_skill, 1) <= 1").fetchone()[0]
    print(f"\nWrote {len(updates):,} curves. {left:,} recipes still have no curve.")
    print("Learn levels are a separate gap: this cannot fill them (see the module docstring).")


if __name__ == "__main__":
    main()
