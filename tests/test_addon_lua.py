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
    with open(path, "w") as f:
        f.write(addondata.build(110, "US PvP • Alliance", updated, items, disenchant.table_json()))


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
