"""Importing recipe difficulty curves from the client's SkillLineAbility table.

Blizzard's recipe endpoint has no difficulty, so without this most of master_recipes sits at the
placeholder 1 and the leveling solver skips it. The client data has its own quirks, and every one
of them is a way to silently corrupt a thousand recipes:

  * MinSkillLineRank is 1 for almost every recipe, so it is not a learn level
  * TrivialSkillLineRankHigh = 0 marks a profession rank (Apprentice, ...), not a recipe
  * the same (skill line, spell) can appear more than once
  * a minority of recipes have gray <= yellow, which would break the skill-up formula
"""

import csv
import importlib

import pytest

from conftest import HOUSE  # noqa: F401  (imported for the db fixture's module side effects)

PROF = "Testcraft"


@pytest.fixture
def mod():
    return importlib.import_module("import_skill_curves")


def write_csv(path, rows, header):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=header)
        w.writeheader()
        w.writerows(rows)
    return str(path)


HEADER = ["ID", "SkillLine", "Spell", "MinSkillLineRank",
          "TrivialSkillLineRankLow", "TrivialSkillLineRankHigh", "Name_lang"]
TAILORING = 197


def row(id_, spell, low, high, name, line=TAILORING, min_rank=1):
    return {"ID": id_, "SkillLine": line, "Spell": spell, "MinSkillLineRank": min_rank,
            "TrivialSkillLineRankLow": low, "TrivialSkillLineRankHigh": high, "Name_lang": name}


def test_green_is_the_clients_midpoint_rule(mod, tmp_path):
    p = write_csv(tmp_path / "sla.csv", [row(1, 100, 100, 140, "Bolt of Woolen Cloth")], HEADER)
    curves, _ = mod.read_skill_line_abilities(p, {})
    (c,) = curves
    assert (c["yellow"], c["green"], c["gray"]) == (100, 120, 140)
    assert c["profession"] == "Tailoring"


def test_green_rounds_down_on_an_odd_span(mod, tmp_path):
    p = write_csv(tmp_path / "sla.csv", [row(1, 100, 100, 141, "Odd Span")], HEADER)
    (c,), _ = mod.read_skill_line_abilities(p, {})
    assert c["green"] == 120, "yellow + (gray - yellow)//2, not a rounded-up half point"


def test_profession_rank_rows_are_skipped(mod, tmp_path):
    """TrivialSkillLineRankHigh = 0 means Apprentice/Journeyman/..., not a craftable recipe."""
    p = write_csv(tmp_path / "sla.csv", [
        row(1, 3908, 1, 0, "Tailoring"),          # the profession rank spell itself
        row(2, 100, 100, 140, "Bolt of Woolen Cloth"),
    ], HEADER)
    curves, counts = mod.read_skill_line_abilities(p, {})
    assert [c["name"] for c in curves] == ["Bolt of Woolen Cloth"]
    assert counts["profession_rank_rows"] == 1


def test_gray_not_above_yellow_is_dropped_not_imported(mod, tmp_path):
    """A zero-width band would make (gray - skill)/(gray - yellow) divide by zero."""
    p = write_csv(tmp_path / "sla.csv", [
        row(1, 100, 150, 150, "Equal Band"),
        row(2, 101, 200, 150, "Inverted Band"),
        row(3, 102, 100, 140, "Good Band"),
    ], HEADER)
    curves, counts = mod.read_skill_line_abilities(p, {})
    assert [c["name"] for c in curves] == ["Good Band"]
    assert counts["gray_not_above_yellow"] == 2


def test_duplicate_spell_rows_collapse_to_lowest_ability_id(mod, tmp_path):
    p = write_csv(tmp_path / "sla.csv", [
        row(900, 100, 999, 1099, "Dup Recipe"),
        row(5, 100, 100, 140, "Dup Recipe"),      # lower ability ID wins
    ], HEADER)
    (c,), counts = mod.read_skill_line_abilities(p, {})
    assert (c["yellow"], c["gray"]) == (100, 140)
    assert counts["duplicate_rows"] == 1


def test_other_skill_lines_are_ignored(mod, tmp_path):
    p = write_csv(tmp_path / "sla.csv", [
        row(1, 100, 100, 140, "Mining Node", line=186),      # Mining: not a tracked profession
        row(2, 101, 100, 140, "Bolt of Woolen Cloth"),
    ], HEADER)
    curves, counts = mod.read_skill_line_abilities(p, {})
    assert [c["name"] for c in curves] == ["Bolt of Woolen Cloth"]
    assert counts["other_skill_line"] == 1


def test_names_can_come_from_a_separate_spellname_csv(mod, tmp_path):
    header = [h for h in HEADER if h != "Name_lang"]
    rows = [{k: v for k, v in row(1, 7777, 100, 140, "x").items() if k != "Name_lang"}]
    p = write_csv(tmp_path / "sla.csv", rows, header)
    names = write_csv(tmp_path / "names.csv", [{"ID": 7777, "Name_lang": "Bolt of Woolen Cloth"}],
                      ["ID", "Name_lang"])
    (c,), _ = mod.read_skill_line_abilities(p, mod.read_spell_names(names))
    assert c["name"] == "Bolt of Woolen Cloth"


def test_exporter_column_naming_variants_are_tolerated(mod, tmp_path):
    """DBC2CSV and wago.tools do not agree on column names."""
    p = write_csv(tmp_path / "sla.csv", [{
        "ID": 1, "skill_line": TAILORING, "spell_id": 100, "req_skill_value": 1,
        "skill_yellow_level": 100, "skill_grey_level": 140, "Name": "Bolt of Woolen Cloth",
    }], ["ID", "skill_line", "spell_id", "req_skill_value",
         "skill_yellow_level", "skill_grey_level", "Name"])
    (c,), _ = mod.read_skill_line_abilities(p, {})
    assert (c["yellow"], c["green"], c["gray"]) == (100, 120, 140)


def test_missing_required_columns_is_a_clean_exit(mod, tmp_path):
    p = write_csv(tmp_path / "sla.csv", [{"ID": 1, "SkillLine": TAILORING}], ["ID", "SkillLine"])
    with pytest.raises(SystemExit) as e:
        mod.read_skill_line_abilities(p, {})
    assert "TrivialSkillLineRank" in str(e.value)


def test_min_skill_line_rank_is_never_trusted_as_a_learn_level(mod, tmp_path):
    """It is 1 for almost every recipe. Parsing keeps it; the writer decides what to do with it."""
    p = write_csv(tmp_path / "sla.csv", [row(1, 100, 280, 320, "Felcloth Bag", min_rank=1)], HEADER)
    (c,), _ = mod.read_skill_line_abilities(p, {})
    assert c["min_rank"] == 1
    assert c["yellow"] == 280, "yellow is the usable signal, not min_rank"


# ------------------------------------------------------------------ writing to master_recipes

def _seed(db, rows):
    """rows: (recipe_id, name, learn, yellow, green, gray, skill_src)"""
    db.execute("DELETE FROM master_recipes WHERE profession = 'Tailoring'")
    for rid, name, l, y, g, gr, src in rows:
        db.execute(
            "INSERT INTO master_recipes (recipe_id, name, profession, category, learn_skill, "
            "yellow_skill, green_skill, gray_skill, output_item_id, yield_qty, reagents_json, skill_src) "
            "VALUES (?, ?, 'Tailoring', 'Cloth', ?, ?, ?, ?, 0, 1, '[]', ?)",
            (rid, name, l, y, g, gr, src))
    db.commit()


def _run(mod, monkeypatch, db, csv_path, argv):
    monkeypatch.setattr(mod.api, "get_db", lambda *a, **k: db)
    monkeypatch.setattr(mod.sys, "argv", ["import_skill_curves.py", "--csv", csv_path, *argv])
    mod.main()


def test_apply_fills_placeholders_and_leaves_learn_alone(mod, monkeypatch, db, tmp_path, capsys):
    _seed(db, [(9101, "Bolt of Woolen Cloth", 75, 1, 1, 1, "")])
    p = write_csv(tmp_path / "sla.csv", [row(1, 100, 100, 140, "Bolt of Woolen Cloth")], HEADER)
    _run(mod, monkeypatch, db, p, ["--apply"])

    got = db.execute("SELECT learn_skill, yellow_skill, green_skill, gray_skill, skill_src "
                     "FROM master_recipes WHERE recipe_id = 9101").fetchone()
    assert tuple(got) == (75, 100, 120, 140, "client_db2")
    assert "Wrote 1 curves" in capsys.readouterr().out


def test_dry_run_writes_nothing(mod, monkeypatch, db, tmp_path, capsys):
    _seed(db, [(9101, "Bolt of Woolen Cloth", 75, 1, 1, 1, "")])
    p = write_csv(tmp_path / "sla.csv", [row(1, 100, 100, 140, "Bolt of Woolen Cloth")], HEADER)
    _run(mod, monkeypatch, db, p, [])

    assert db.execute("SELECT gray_skill FROM master_recipes WHERE recipe_id = 9101").fetchone()[0] == 1
    assert "DRY RUN" in capsys.readouterr().out


def test_a_real_learn_level_above_yellow_is_kept(mod, monkeypatch, db, tmp_path):
    """Arcanite Skeleton Key is taught at 275 and grays at 260: it never grants a skill-up.
    That is a real utility recipe, not broken data, and pulling learn down to yellow would
    invent a 250-260 window nobody can use."""
    _seed(db, [(9101, "Arcanite Skeleton Key", 275, 1, 1, 1, "")])
    p = write_csv(tmp_path / "sla.csv", [row(1, 100, 250, 260, "Arcanite Skeleton Key")], HEADER)
    _run(mod, monkeypatch, db, p, ["--apply"])

    got = db.execute("SELECT learn_skill, yellow_skill, gray_skill FROM master_recipes "
                     "WHERE recipe_id = 9101").fetchone()
    assert tuple(got) == (275, 250, 260)

    import leveling
    assert leveling._skill_up_prob(275, 275, 250, 255, 260) == 0.0, "already gray when you learn it"


def test_an_unknown_learn_level_defaults_to_yellow(mod, monkeypatch, db, tmp_path):
    """Left at 1, a recipe that turns yellow at 280 would read as a guaranteed skill-up at
    skill 1 and the solver would route a level-one tailor through Felcloth Bags."""
    _seed(db, [(9101, "Felcloth Bag", 1, 1, 1, 1, "")])
    p = write_csv(tmp_path / "sla.csv", [row(1, 100, 260, 290, "Felcloth Bag")], HEADER)
    _run(mod, monkeypatch, db, p, ["--apply"])

    got = db.execute("SELECT learn_skill, yellow_skill, gray_skill FROM master_recipes "
                     "WHERE recipe_id = 9101").fetchone()
    assert tuple(got) == (260, 260, 290)

    import leveling
    assert leveling._skill_up_prob(50, 260, 260, 275, 290) == 0.0, "not craftable at skill 50"


def test_min_skill_line_rank_fills_an_unknown_learn_when_it_says_something(mod, monkeypatch, db, tmp_path):
    _seed(db, [(9101, "Bolt of Woolen Cloth", 1, 1, 1, 1, "")])
    p = write_csv(tmp_path / "sla.csv",
                  [row(1, 100, 100, 140, "Bolt of Woolen Cloth", min_rank=75)], HEADER)
    _run(mod, monkeypatch, db, p, ["--apply"])

    assert db.execute("SELECT learn_skill FROM master_recipes WHERE recipe_id = 9101").fetchone()[0] == 75


def test_player_confirmed_curves_are_kept_and_disagreements_reported(mod, monkeypatch, db, tmp_path, capsys):
    _seed(db, [(9101, "Bolt of Woolen Cloth", 75, 110, 130, 150, "forever")])
    p = write_csv(tmp_path / "sla.csv", [row(1, 100, 100, 140, "Bolt of Woolen Cloth")], HEADER)
    _run(mod, monkeypatch, db, p, ["--apply"])

    got = db.execute("SELECT yellow_skill, gray_skill, skill_src FROM master_recipes "
                     "WHERE recipe_id = 9101").fetchone()
    assert tuple(got) == (110, 150, "forever"), "player data wins without --force"
    out = capsys.readouterr().out
    assert "players 110/150 vs client 100/140" in out


def test_force_overwrites_player_confirmed_curves(mod, monkeypatch, db, tmp_path):
    _seed(db, [(9101, "Bolt of Woolen Cloth", 75, 110, 130, 150, "forever")])
    p = write_csv(tmp_path / "sla.csv", [row(1, 100, 100, 140, "Bolt of Woolen Cloth")], HEADER)
    _run(mod, monkeypatch, db, p, ["--apply", "--force"])

    got = db.execute("SELECT yellow_skill, gray_skill, skill_src FROM master_recipes "
                     "WHERE recipe_id = 9101").fetchone()
    assert tuple(got) == (100, 140, "client_db2")


def test_refuses_to_write_when_almost_nothing_matches(mod, monkeypatch, db, tmp_path):
    """Wrong build or an unsynced master_recipes should not quietly import three recipes."""
    _seed(db, [(9101, "Bolt of Woolen Cloth", 75, 1, 1, 1, "")])
    rows = [row(i, 100 + i, 100, 140, f"Nonexistent Recipe {i}") for i in range(20)]
    p = write_csv(tmp_path / "sla.csv", rows, HEADER)
    with pytest.raises(SystemExit) as e:
        _run(mod, monkeypatch, db, p, ["--apply"])
    assert "refusing to write" in str(e.value)


def test_a_retail_export_is_refused_not_imported(mod, monkeypatch, db, tmp_path):
    """Retail has the same table and column names, so it parses cleanly and would silently
    import the wrong numbers. The tell is how high the grays go: Forever build 1.60.1.71309
    tops out at 365, retail 12.1.7.71087 grays First Aid at 800 and Tailoring at 655."""
    _seed(db, [(9101 + i, f"Retail Recipe {i}", 1, 1, 1, 1, "") for i in range(10)])
    rows = [row(i, 100 + i, 500, 655, f"Retail Recipe {i}") for i in range(10)]
    p = write_csv(tmp_path / "sla.csv", rows, HEADER)
    with pytest.raises(SystemExit) as e:
        _run(mod, monkeypatch, db, p, ["--apply"])
    msg = str(e.value)
    assert "retail export" in msg and "1.60" in msg
    assert db.execute("SELECT gray_skill FROM master_recipes WHERE recipe_id = 9101").fetchone()[0] == 1


def test_grays_above_300_are_normal_and_do_not_trip_the_guard(mod, monkeypatch, db, tmp_path, capsys):
    """A recipe learned near the cap can gray at a rank nobody can reach: Enchant Weapon -
    Crusader grays at 360 in the real Forever export, Runecloth Shoulders at 305. Treating
    300 as a ceiling would reject the correct file."""
    _seed(db, [(9200 + i, f"Recipe {i}", 1, 1, 1, 1, "") for i in range(40)])
    rows = [row(i, 100 + i, 320, 360, f"Recipe {i}") for i in range(39)]
    rows.append(row(99, 999, 300, 320, "Recipe 39"))
    p = write_csv(tmp_path / "sla.csv", rows, HEADER)
    _run(mod, monkeypatch, db, p, ["--apply"])
    assert "Wrote 40 curves" in capsys.readouterr().out
