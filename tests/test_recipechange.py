import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "web"))
import recipechange as R  # noqa: E402

DREAMFOIL, ICECAP, VIAL, GROMS = 13463, 13467, 18256, 8846

# Shaped like Blizzard's hotfix thread: <h2>, bold date paragraphs, <hr> between
# dates, profession names as bold list items with a nested list of changes.
POST = """
<h2>Hotfixes</h2>
<p><strong>December 11, 2026</strong></p>
<p><strong>Professions</strong></p>
<ul>
<li><strong>Alchemy</strong>
<ul>
<li>Major Mana Potion now requires 2 Dreamfoil (was 3) and 1 Icecap (was 2).</li>
<li>Mighty Rage Potion now requires 2 Gromsblood (was 3).</li>
<li>Greater Cleric&#8217;s Elixir now requires 2 Arthas&#8217; Tears (was 3).</li>
<li>Elixir of Sages now uses a Crystal Vial instead of an Imbued Vial.</li>
<li>Elixir of the Owl now requires 3 Dreamfoil (was 4) and a Crystal Vial (was Imbued Vial).</li>
<li><em>Developer&#8217;s note: we will keep watching consumable prices.</em></li>
</ul>
</li>
</ul>
<hr>
<p><strong>December 9, 2026</strong></p>
<ul><li><strong>Cooking</strong><ul>
<li>Flask of Distilled Wisdom now requires 20 Dreamfoil (was 30), 6 Icecap (was 10), and 1 Crystal Vial (was 1).</li>
<li>Strange Stew now requires some odd thing.</li>
</ul></li></ul>
"""


def test_parse_hotfix_post_reads_dates_and_changes():
    got = R.parse_hotfix_post(POST)
    by = {g["recipe"]: g for g in got}
    assert by["Major Mana Potion"]["date"] == "December 11, 2026"
    assert by["Major Mana Potion"]["mats"] == {"Dreamfoil": (2, 3), "Icecap": (1, 2)}
    assert by["Mighty Rage Potion"]["mats"] == {"Gromsblood": (2, 3)}
    assert by["Greater Cleric's Elixir"]["mats"] == {"Arthas' Tears": (2, 3)}   # curly quotes cleaned
    assert by["Flask of Distilled Wisdom"]["date"] == "December 9, 2026"
    assert by["Flask of Distilled Wisdom"]["mats"]["Crystal Vial"] == (1, 1)
    assert by["Strange Stew"]["mats"] is None          # kept as text, never applied
    assert "Elixir of Sages" not in by                 # "uses ... instead" isn't a quantity line


def test_decide_api_respects_live_floor_changes():
    old, new = {DREAMFOIL: 3, ICECAP: 2, VIAL: 1}, {DREAMFOIL: 2, ICECAP: 1, VIAL: 1}
    # no override: the API decides
    assert R.decide_api(new, old, None) == (new, False)
    assert R.decide_api(old, old, None) == (None, False)
    obs = {"reagents": new, "api_reagents": old}
    assert R.decide_api(old, new, obs) == (None, False)      # API still behind: keep the live change
    assert R.decide_api(new, new, obs) == (None, True)       # API caught up: drop the override
    newer = {DREAMFOIL: 1, ICECAP: 1, VIAL: 1}
    assert R.decide_api(newer, new, obs) == (newer, True)    # API shows a later change


def test_consensus_needs_two_installs_and_uses_latest_report_each():
    old, new = {GROMS: 3}, {GROMS: 2}
    assert R.consensus([("a", 1, new)], old) is None                          # one player isn't enough
    assert R.consensus([("a", 1, new), ("b", 2, [[GROMS, 2]])], old) == new
    assert R.consensus([("a", 1, new), ("b", 2, new), ("c", 3, old), ("d", 4, old)], old) is None   # tie
    # install a saw the old recipe, then the new one: only its latest counts
    assert R.consensus([("a", 1, old), ("a", 5, new), ("b", 6, new), ("c", 2, old)], old) == new
    assert R.consensus([("a", 1, old), ("b", 2, old)], old) is None          # nothing changed


def test_line_status():
    names = {DREAMFOIL: "Dreamfoil", ICECAP: "Icecap", VIAL: "Crystal Vial"}
    mats = {"Dreamfoil": (2, 3), "Icecap": (1, 2)}
    assert R.line_status(mats, {DREAMFOIL: 3, ICECAP: 2, VIAL: 1}, names) == "announced"
    assert R.line_status(mats, {DREAMFOIL: 2, ICECAP: 1, VIAL: 1}, names) == "live"
    assert R.line_status(mats, {DREAMFOIL: 5, ICECAP: 9}, names) == "unclear"
    assert R.line_status(None, {}, names) == "unclear"


def test_describe():
    names = {DREAMFOIL: "Dreamfoil", ICECAP: "Icecap", VIAL: "Crystal Vial"}
    assert R.describe({DREAMFOIL: 3, ICECAP: 2, VIAL: 1}, {DREAMFOIL: 2, ICECAP: 1, VIAL: 1}, names) == \
        "2 Dreamfoil (was 3), 1 Icecap (was 2)"


def test_zero_quantity_materials_are_ignored():
    assert R.canon({DREAMFOIL: 2, ICECAP: 0}) == ((DREAMFOIL, 2),)
    # Blizzard listing "0 x Icecap" isn't a change, and never stores a 0
    assert R.decide_api({DREAMFOIL: 2, ICECAP: 0}, {DREAMFOIL: 2}, None) == (None, False)
    assert R.decide_api({DREAMFOIL: 1, ICECAP: 0}, {DREAMFOIL: 2}, None) == ({DREAMFOIL: 1}, False)


def test_planned_from_lines_for_owner_confirmation():
    ids = {"dreamfoil": DREAMFOIL, "icecap": ICECAP, "gromsblood": GROMS}
    stored = {1: {DREAMFOIL: 3, ICECAP: 2, VIAL: 1}, 2: {GROMS: 3}, 3: {GROMS: 9}}
    lines = [(10, 1, "Major Mana", {"Dreamfoil": (2, 3), "Icecap": (1, 2)}),
             (11, 2, "Rage", {"Gromsblood": (2, 3)}),
             (12, 3, "Odd", {"Gromsblood": (2, 3)}),          # stored 9: not this recipe's "was"
             (13, None, "Unknown recipe", {"Dreamfoil": (1, 2)}),
             (14, 1, "Text only", None)]
    plans, skipped = R.planned_from_lines(lines, stored, ids)
    assert plans[1] == ({DREAMFOIL: 3, ICECAP: 2, VIAL: 1}, {DREAMFOIL: 2, ICECAP: 1, VIAL: 1}, [10])
    assert plans[2][1] == {GROMS: 2}
    assert 3 not in plans and {s[0] for s in skipped} == {12, 13, 14}
    # already applied: nothing changes, the line is still marked live
    again, _ = R.planned_from_lines([lines[1]], {2: {GROMS: 2}}, ids)
    assert R.canon(again[2][0]) == R.canon(again[2][1]) and again[2][2] == [11]


def test_item_swaps_are_read_and_confirmed():
    got = {g["recipe"]: g for g in R.parse_hotfix_post(POST)}
    assert got["Elixir of the Owl"]["mats"] == {"Dreamfoil": (3, 4), "Crystal Vial": (1, 0), "Imbued Vial": (0, 1)}
    IMBUED = 8925
    ids = {"dreamfoil": DREAMFOIL, "crystal vial": VIAL, "imbued vial": IMBUED}
    names = {DREAMFOIL: "Dreamfoil", VIAL: "Crystal Vial", IMBUED: "Imbued Vial"}
    stored = {7: {DREAMFOIL: 4, IMBUED: 1}}
    assert R.line_status(got["Elixir of the Owl"]["mats"], stored[7], names) == "announced"
    plans, skipped = R.planned_from_lines([(1, 7, "Owl", got["Elixir of the Owl"]["mats"])], stored, ids)
    assert not skipped and plans[7][1] == {DREAMFOIL: 3, VIAL: 1}
    assert R.line_status(got["Elixir of the Owl"]["mats"], plans[7][1], names) == "live"
