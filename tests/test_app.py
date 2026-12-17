"""The Windows app's SavedVariables parser and upload builder (app/ForeverTicker),
run under mono against a SavedVariables file written by the real addon in Lua 5.1
(tests/lua/scenario_flows.lua), and its upload put through the server's own checks
(web/floor.py). Skipped when mcs, mono or lua5.1 are missing, unless FT_REQUIRE_APP=1.
"""
import json
import os
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "web"))
sys.path.insert(0, os.path.join(ROOT, "tests"))
import floor  # noqa: E402

TOOLS = [shutil.which(t) for t in ("mcs", "mono", "lua5.1")]
if not all(TOOLS):
    if os.environ.get("FT_REQUIRE_APP") == "1":
        raise RuntimeError("mcs, mono and lua5.1 are required (FT_REQUIRE_APP=1)")
    pytest.skip("mcs/mono/lua5.1 not installed", allow_module_level=True)

REFS = "/usr/lib/mono/4.8-api"
APP = os.path.join(ROOT, "app")


def test_app_builds(tmp_path):
    p = subprocess.run([os.path.join(APP, "build.sh"), str(tmp_path)], capture_output=True, text=True)
    assert p.returncode == 0, p.stdout + p.stderr
    assert (tmp_path / "ForeverTickerFloor.exe").stat().st_size > 20000


def test_saved_vars_to_upload(tmp_path):
    import test_addon_lua as t
    exe = tmp_path / "AppCheck.exe"
    refs = [f"-r:{REFS}/{d}" for d in ("mscorlib.dll", "System.dll", "System.Core.dll")]
    p = subprocess.run(["mcs", "-nostdlib", "-noconfig", "-sdk:4.5", "-target:exe", f"-out:{exe}", *refs,
                        os.path.join(APP, "ForeverTicker", "SavedVars.cs"), os.path.join(APP, "ForeverTicker", "Floor.cs"), os.path.join(APP, "ForeverTicker", "Versions.cs"),
                        os.path.join(APP, "tests", "AppCheck.cs")], capture_output=True, text=True)
    assert p.returncode == 0, p.stdout + p.stderr

    sv = tmp_path / "ForeverTicker.lua"
    orig = t.run.__globals__["LUA_DIR"]
    # write SV_OUT before the scenario runs
    scen = tmp_path / "scen"
    scen.mkdir()
    for name in os.listdir(orig):
        shutil.copy(os.path.join(orig, name), scen / name)
    (scen / "scenario_flows.lua").write_text(f'SV_OUT = "{sv}"\n' + (scen / "scenario_flows.lua").read_text())
    t.LUA_DIR = str(scen)
    try:
        r, _ = t.run("scenario_flows.lua", tmp_path, with_data=False)
    finally:
        t.LUA_DIR = orig
    assert r.returncode == 0, r.stderr + r.stdout
    assert "ForeverTickerDB = {" in sv.read_text() and "-- [1]" in sv.read_text()

    p = subprocess.run(["mono", str(exe), str(sv), str(tmp_path)], capture_output=True, text=True)
    assert p.returncode == 0, p.stdout + p.stderr
    assert "second=none" in p.stdout, p.stdout          # watermarks stop re-sending
    assert "edges=ok" in p.stdout and "off=none" in p.stdout, p.stdout
    assert "versions=ok" in p.stdout, p.stdout                # self-update only ever moves forward

    # the app's Sent.lua tells the addon what's already uploaded: nothing waits, and sent rows are dropped
    sent = (tmp_path / "Sent.lua").read_text()
    assert sent.count("ForeverTickerSent = { at = 1800000000, scan = ") == 1, sent
    check = tmp_path / "sent_check.lua"
    check.write_text(f'SV_FILE = "{sv}"\nSENT_FILE = "{tmp_path / "Sent.lua"}"\nADDON_DIR = "{t.ADDON}"\n'
                     + open(os.path.join(orig, "wowmock.lua")).read() + "\n" + open(os.path.join(orig, "scenario_sent.lua")).read())
    r = subprocess.run([t.LUA, str(check)], capture_output=True, text=True, timeout=30)
    assert r.returncode == 0 and "SENT OK" in r.stdout, r.stdout + r.stderr

    body = (tmp_path / "first.json").read_bytes()
    up = floor.check_envelope(body)
    assert up["house"] == 110 and up["addon"] == "2.0.0-test"
    parsed = floor.parse(json.loads(body), t.NOW)
    for kind, got in parsed.items():
        assert len(got["rows"]) == got["sent"], (kind, got)
    assert {"scan", "trade", "disenchant", "skill", "trainer", "vendor", "vendor_sale", "recipe"} <= set(parsed)
