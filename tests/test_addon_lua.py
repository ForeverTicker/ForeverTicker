"""Runs addon/Core.lua in real Lua against a small WoW API mock (tests/lua/wowmock.lua).

Uses the system Lua 5.4 library through ctypes, so no `lua` binary is needed. WoW runs Lua 5.1, so this
catches syntax errors, nil calls, wrong argument orders and layout regressions, not 5.1-only differences.
Skipped when liblua5.4 isn't installed, unless FT_REQUIRE_LUA=1 (set in CI).
"""
import ctypes
import ctypes.util
import os

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LUA_DIR = os.path.join(ROOT, "tests", "lua")


def _liblua():
    for name in (ctypes.util.find_library("lua5.4"), "liblua5.4.so.0", "/usr/lib/x86_64-linux-gnu/liblua5.4.so.0"):
        if not name:
            continue
        try:
            return ctypes.CDLL(name)
        except OSError:
            continue
    return None


L = _liblua()
if L is None:
    if os.environ.get("FT_REQUIRE_LUA") == "1":
        raise RuntimeError("liblua5.4 is required (FT_REQUIRE_LUA=1) but was not found")
    pytest.skip("liblua5.4 not installed", allow_module_level=True)

L.luaL_newstate.restype = ctypes.c_void_p
L.luaL_openlibs.argtypes = [ctypes.c_void_p]
L.luaL_loadbufferx.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_size_t, ctypes.c_char_p, ctypes.c_char_p]
L.lua_pcallk.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p]
L.lua_tolstring.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]
L.lua_tolstring.restype = ctypes.c_char_p
L.lua_close.argtypes = [ctypes.c_void_p]


def run_lua(*paths):
    st = L.luaL_newstate()
    L.luaL_openlibs(st)
    try:
        for p in paths:
            code = open(p, "rb").read()
            if L.luaL_loadbufferx(st, code, len(code), ("@" + os.path.relpath(p, ROOT)).encode(), None) != 0:
                return "compile error: " + L.lua_tolstring(st, -1, None).decode()
            if L.lua_pcallk(st, 0, 0, 0, None, None) != 0:
                return "runtime error: " + L.lua_tolstring(st, -1, None).decode()
        return "OK"
    finally:
        L.lua_close(st)


CORE = os.path.join(ROOT, "addon", "Core.lua")
MOCK = os.path.join(LUA_DIR, "wowmock.lua")


def test_core_lua_loads():
    assert run_lua(MOCK, CORE) == "OK"


def test_tooltip_layout():
    assert run_lua(MOCK, CORE, os.path.join(LUA_DIR, "fixture_data.lua"), os.path.join(LUA_DIR, "scenario_tooltip.lua")) == "OK"


def test_addon_flows():
    assert run_lua(MOCK, CORE, os.path.join(LUA_DIR, "scenario_flows.lua")) == "OK"
