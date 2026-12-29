"""The daily price pack (server/build_price_pack.py): 24 load-on-demand realm folders."""
import io
import os
import sys
import zipfile

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))
import build_price_pack as P  # noqa: E402


def fake(house):
    return f"-- ForeverTicker Floor data\nForeverTickerData = {{\n  format = 2, house = {house}, items = {{}},\n}}\n"


def test_pack_has_every_realm_as_its_own_load_on_demand_folder():
    z = zipfile.ZipFile(io.BytesIO(P.build(fake, version="2026.12.29")))
    names = z.namelist()
    folders = {n.split("/")[0] for n in names}
    assert len(folders) == 24 and "ForeverTicker_Prices_113" in folders and "ForeverTicker_Prices_30114" in folders
    assert all(n.count("/") == 1 for n in names)                       # CurseForge: only folders at the root
    toc = z.read("ForeverTicker_Prices_113/ForeverTicker_Prices_113.toc").decode()
    assert "## LoadOnDemand: 1" in toc and "US PvP Horde" in toc and "## Interface: 16001" in toc
    lua = z.read("ForeverTicker_Prices_113/Prices.lua").decode()
    assert "ForeverTickerPack = {" in lua and "ForeverTickerData" not in lua and "house = 113" in lua


def test_a_broken_price_file_stops_the_build():
    with pytest.raises(ValueError):
        P.pack_lua("nothing here")
