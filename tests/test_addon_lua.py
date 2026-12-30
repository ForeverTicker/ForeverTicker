"""Runs the v2 addon (addon/ForeverTicker) in real Lua 5.1, WoW's version, against a
small WoW API mock (tests/lua/wowmock.lua).

The price fixture is written by the server's own web/addondata.py and the rows the
addon records are put through the server's own web/floor.py checks, so the addon,
the data file and the upload format can't drift apart unnoticed.
Skipped when lua5.1 isn't installed, unless FT_REQUIRE_LUA=1.
"""
import datetime as dt
import json
import re
import os
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "web"))
import addondata  # noqa: E402
import disenchant  # noqa: E402
import floor  # noqa: E402

LUA = shutil.which("lua5.1")
if not LUA:
    if os.environ.get("FT_REQUIRE_LUA") == "1":
        raise RuntimeError("lua5.1 is required (FT_REQUIRE_LUA=1) but was not found")
    pytest.skip("lua5.1 not installed", allow_module_level=True)

ADDON = os.path.join(ROOT, "addon", "ForeverTicker")
LUA_DIR = os.path.join(ROOT, "tests", "lua")
NOW = 1800000000


def fixture(path):
    items = {
        13468: {"market_c": 1150000, "p5_c": 1117000, "min_c": 1060000, "qty": 112, "region_c": 1180000,
                "avg7_c": 1134000, "sold_per_day": 42.5, "sell_through": 0.31},
        4: {"p5_c": 2000, "min_c": 1900, "qty": 30, "avg7_c": 1900, "sold_per_day": 36.4, "sell_through": 0.45,
            "craft_c": 358},
        1: {"p5_c": 100, "min_c": 90, "qty": 500},
        9001: {"p5_c": 9500, "min_c": 9000, "qty": 3},
        16204: {"market_c": 1500}, 16203: {"market_c": 9000}, 14344: {"market_c": 30000},
    }
    updated = dt.datetime.fromtimestamp(NOW - 1800, dt.timezone.utc)
    names = {13468: "Black Lotus", 4: "Healing Potion", 1: "Linen Cloth", 9001: "Green Bracers of the Owl",
             2589: "Linen Cloth Scrap", 13444: "Major Mana Potion"}
    recipes = [
        # Healing Potion: 2 Linen Cloth, skill colours 55/75/95, sells for 20s -> profit
        {"recipe_id": 2337, "out": 4, "profession": "Alchemy", "cost_c": 358, "name": "Healing Potion",
         "mats": {"reagents": [{"item_id": 1, "qty": 2, "how": "buy", "unit_c": 100}], "avg_yield": 1},
         "skill_learn": 55, "skill_yellow": 75, "skill_green": 95, "skill_gray": 115},
        # Major Mana Potion: dear, no AH price for the output -> no profit shown
        {"recipe_id": 17580, "out": 13444, "profession": "Alchemy", "cost_c": 18000, "name": "Major Mana Potion",
         "mats": {"reagents": [{"item_id": 13468, "qty": 1, "how": "buy", "unit_c": 18000}], "avg_yield": 1},
         "skill_learn": 295, "skill_yellow": 310, "skill_green": 320, "skill_gray": 330},
        # an enchant: no output item, named
        {"recipe_id": 7418, "out": None, "profession": "Enchanting", "cost_c": 500, "name": "Enchant Bracer - Minor Health",
         "mats": {"reagents": [{"item_id": 1, "qty": 1, "how": "buy", "unit_c": 100}], "avg_yield": 1, "cooldown": False},
         "skill_learn": 1, "skill_yellow": 70, "skill_green": 90, "skill_gray": 110},
    ]
    # 7-day history: Black Lotus rising from 100g to 115g, Linen Cloth flat
    lotus = [1000000 + 5357 * i for i in range(28)]
    hist = addondata.hist_rows({13468: lotus, 1: [100] * 28},
                               {13468: [40, 41, 42, 43, 44, 45, 46], 1: [500] * 7})
    with open(path, "w") as f:
        f.write(addondata.build(110, "US PvP • Alliance", updated, items, disenchant.table_json(),
                                names=names, recipes=recipes, hist=hist, hist_start=NOW - 27 * 21600,
                                routes=ROUTES))


# Alchemy, as web/leveling.py plan() returns it (only the fields the addon file uses).
# 1-60 uses a recipe that isn't in `recipes`, so it ships its name; 60-100 needs a vendor pattern.
ROUTES = {"Alchemy": [
    {"from_skill": 60, "to_skill": 100, "recipe_id": 2337, "est_crafts": 49.2, "pattern_source": "Vendor",
     "pattern_item_id": 9002, "name": "Healing Potion",
     "mats": [{"item_id": 1, "qty": 98, "source": "Vendor", "unit_live_c": 80}]},
    {"from_skill": 1, "to_skill": 60, "recipe_id": 2330, "est_crafts": 60, "pattern_source": "Trainer",
     "pattern_item_id": None, "name": "Minor Healing Potion",
     "mats": [{"item_id": 1, "qty": 60, "source": "Vendor", "unit_live_c": 80}]},
]}


def run(scenario, tmp_path, with_data=True):
    data = tmp_path / "Data.lua"
    fixture(data)
    rows = tmp_path / "rows.json"
    prelude = (f'ADDON_DIR = "{ADDON}"\nROWS_OUT = "{rows}"\n'
               + open(os.path.join(LUA_DIR, "wowmock.lua")).read()
               + (f'\nlocal _load = loadAddon\nfunction loadAddon(d) local ns = _load(d) dofile("{data}") return ns end\n'
                  if with_data else ""))
    script = tmp_path / "run.lua"
    script.write_text(prelude + "\n" + open(os.path.join(LUA_DIR, scenario)).read())
    p = subprocess.run([LUA, str(script)], capture_output=True, text=True, timeout=30)
    return p, rows


def test_every_file_compiles():
    for name in os.listdir(ADDON):
        if name.endswith(".lua"):
            p = subprocess.run([shutil.which("luac5.1") or LUA, "-p", os.path.join(ADDON, name)]
                               if shutil.which("luac5.1") else [LUA, "-e", f'assert(loadfile("{os.path.join(ADDON, name)}"))'],
                               capture_output=True, text=True)
            assert p.returncode == 0, p.stderr


def test_toc_lists_every_file_and_interface():
    toc = open(os.path.join(ADDON, "ForeverTicker.toc")).read()
    assert "## Interface: " + addondata.ADDON_INTERFACE in toc, "ForeverTicker_Data.toc must use the addon's Interface number"
    assert "Data.lua" not in toc.split("\n\n", 1)[1], "prices live in ForeverTicker_Data, not in the addon folder"
    assert "## Interface: 16001" in toc and "## SavedVariables: ForeverTickerDB" in toc
    listed = {line.strip() for line in toc.splitlines() if line.strip().endswith(".lua")}
    assert listed == {n for n in os.listdir(ADDON) if n.endswith(".lua")}


def test_no_tsm_anywhere():
    for name in os.listdir(ADDON):
        if name.endswith((".lua", ".toc")):
            text = open(os.path.join(ADDON, name)).read().lower()
            assert not re.search(r"\btsm\b", text) and "tradeskillmaster" not in text, name


def test_tooltip(tmp_path):
    p, _ = run("scenario_tooltip.lua", tmp_path)
    assert p.returncode == 0, p.stderr + p.stdout


def test_settings_upgrade_resets_tooltip_lines_once(tmp_path):
    p, _ = run("scenario_migrate4.lua", tmp_path)
    assert p.returncode == 0, p.stderr + p.stdout


def test_scans_belong_to_their_own_realm_and_faction(tmp_path):
    p, _ = run("scenario_house.lua", tmp_path)
    assert p.returncode == 0, p.stderr + p.stdout


def test_flows_and_rows_pass_server_checks(tmp_path):
    p, rows = run("scenario_flows.lua", tmp_path, with_data=False)
    assert p.returncode == 0, p.stderr + p.stdout
    q = json.loads(rows.read_text())
    up = {"trades": q["trades"], "disenchants": q["disenchants"], "skills": q["skills"],
          "trainers": q["trainers"], "vendors": q["vendors"], "vendor_sales": q["vendorSales"],
          "recipes": q["recipes"]}
    parsed = floor.parse(up, NOW)
    for kind, got in parsed.items():
        assert len(got["rows"]) == got["sent"], (kind, got)    # nothing the addon records is refused
    assert {k for k in parsed} == {"trade", "disenchant", "skill", "trainer", "vendor", "vendor_sale", "recipe"}


def test_window_and_bar(tmp_path):
    p, _ = run("scenario_window.lua", tmp_path)
    assert p.returncode == 0, p.stdout + p.stderr
    assert "WINDOW OK" in p.stdout, p.stdout + p.stderr


@pytest.mark.parametrize("condition", ["full", "nodata", "nocache", "bare", "odd"])
def test_stress_every_page_event_and_button(tmp_path, condition):
    """No Lua error anywhere: every page, /ft command, event, theme, click and frame script,
    with no price file, an empty item cache, a price file without extras, or odd skills."""
    orig = LUA_DIR
    scen = tmp_path / "scen"
    shutil.copytree(orig, scen)
    (scen / "scenario_stress.lua").write_text(f'CONDITION = "{condition}"\n' + (scen / "scenario_stress.lua").read_text())
    globals()["LUA_DIR"] = str(scen)
    try:
        p, _ = run("scenario_stress.lua", tmp_path)
    finally:
        globals()["LUA_DIR"] = orig
    assert p.returncode == 0, p.stdout + p.stderr
    assert "STRESS OK " + condition in p.stdout, p.stdout + p.stderr


def test_v1_app_gets_an_update_notice(tmp_path):
    """v1's app still downloads Data.lua into the v1 addon: its copy also says how to update,
    once, after login; v2's app and browsers get the plain file."""
    assert addondata.is_v1_app("ForeverTicker/0.1.0-alpha.65")
    assert not addondata.is_v1_app("ForeverTicker-Floor/2.3.0-beta.1") and not addondata.is_v1_app(None)
    assert not addondata.is_v1_app("Mozilla/5.0")
    data = tmp_path / "Data.lua"
    fixture(data)
    script = tmp_path / "v1.lua"
    script.write_text(open(os.path.join(LUA_DIR, "wowmock.lua")).read() + "\n"
                      + "SAID = {}\nDEFAULT_CHAT_FRAME = { AddMessage = function(_, m) SAID[#SAID + 1] = m end }\n"
                      + data.read_text() + addondata.V1_NOTICE + data.read_text() + addondata.V1_NOTICE
                      + '\nfire("PLAYER_ENTERING_WORLD"); runTimers(); fire("PLAYER_ENTERING_WORLD"); runTimers()\n'
                      + 'assert(ForeverTickerData.format == 2)\n'
                      + 'assert(#SAID == 1 and SAID[1]:find("Check for updates"), "said once: " .. #SAID)\n'
                      + 'io.write("V1 OK")\n')
    p = subprocess.run([LUA, str(script)], capture_output=True, text=True, timeout=30)
    assert p.returncode == 0 and "V1 OK" in p.stdout, p.stdout + p.stderr


def test_shift_never_reenters_secure_buttons_or_in_combat(tmp_path):
    p, _ = run("scenario_shiftsecure.lua", tmp_path)
    assert p.returncode == 0, p.stderr + p.stdout


def test_guild_price_questions_popup_and_one_answer(tmp_path):
    p, _ = run("scenario_guild.lua", tmp_path)
    assert p.returncode == 0, p.stderr + p.stdout


def test_disenchant_found_from_bag_change(tmp_path):
    p, _ = run("scenario_debags.lua", tmp_path)
    assert p.returncode == 0, p.stderr + p.stdout


def test_daily_price_pack(tmp_path):
    p, _ = run("scenario_pack.lua", tmp_path, with_data=False)
    assert p.returncode == 0, p.stderr + p.stdout


def test_soulbound_items_not_valued_at_ah_prices(tmp_path):
    p, _ = run("scenario_bound.lua", tmp_path)
    assert p.returncode == 0, p.stderr + p.stdout


def test_arcane_salvager_on_each_disenchant(tmp_path):
    p, _ = run("scenario_salvager.lua", tmp_path)
    assert p.returncode == 0, p.stderr + p.stdout
